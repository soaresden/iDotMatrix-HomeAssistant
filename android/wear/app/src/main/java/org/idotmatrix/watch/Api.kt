package org.idotmatrix.watch

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Handler
import android.os.Looper
import android.util.LruCache
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.Executors

/** One GIF of the gallery, and the folders and collections the watch browses. */
data class Gif(val file: String, val title: String)
data class Category(val name: String, val items: List<Gif>, val hidden: Boolean = false)

/**
 * Pixel Studio's watch API on Home Assistant (/api/idotmatrix/watch), with the watch's own key.
 * Calls run on a small pool; their answer comes back on the main thread.
 */
object Api {
    private const val PREFS = "pixel_studio"
    private val pool = Executors.newFixedThreadPool(4)
    private val main = Handler(Looper.getMainLooper())

    var url = ""
        private set
    private var key = ""

    /** The gallery as last loaded: the grid and the viewer read it. */
    var categories: List<Category> = emptyList()

    /** Thumbnails, by "file@size". */
    val stills = object : LruCache<String, Bitmap>(8 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Bitmap) = value.byteCount
    }

    fun load(context: Context) {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        url = prefs.getString("url", "") ?: ""
        key = prefs.getString("key", "") ?: ""
    }

    /** Set from the PC: adb shell am start -n org.idotmatrix.watch/.MainActivity --es url … --es key … */
    fun save(context: Context, newUrl: String, newKey: String) {
        url = newUrl.trimEnd('/')
        key = newKey.trim()
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("url", url).putString("key", key).apply()
    }

    val configured get() = url.isNotEmpty() && key.isNotEmpty()

    private fun open(path: String, timeout: Int): HttpURLConnection {
        val connection = URL("$url/api/idotmatrix/watch/$path").openConnection() as HttpURLConnection
        connection.connectTimeout = 6000
        connection.readTimeout = timeout
        connection.setRequestProperty("Authorization", "Bearer $key")
        return connection
    }

    private fun read(connection: HttpURLConnection): ByteArray {
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val body = stream?.use { it.readBytes() } ?: ByteArray(0)
        if (code !in 200..299) {
            val message = runCatching { JSONObject(String(body)).optString("message") }.getOrNull()
            throw Exception(when {
                code == 401 -> "Clé refusée par Home Assistant"
                !message.isNullOrEmpty() -> message
                else -> "Erreur $code"
            })
        }
        return body
    }

    private fun <T> run(work: () -> T, done: (Result<T>) -> Unit) {
        pool.execute {
            val result = runCatching(work)
            main.post { done(result) }
        }
    }

    fun get(path: String, done: (Result<JSONObject>) -> Unit) =
        run({ JSONObject(String(read(open(path, 15000)))) }, done)

    fun action(body: JSONObject, done: (Result<JSONObject>) -> Unit) = run({
        // A reset can switch the plug off and on: up to two minutes.
        val connection = open("action", 130000)
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.setRequestProperty("Content-Type", "application/json")
        connection.outputStream.use { it.write(body.toString().toByteArray()) }
        JSONObject(String(read(connection)))
    }, done)

    fun bytes(path: String, done: (Result<ByteArray>) -> Unit) = run({ read(open(path, 30000)) }, done)

    fun still(file: String, size: Int, done: (Bitmap?) -> Unit) {
        val cacheKey = "$file@$size"
        stills.get(cacheKey)?.let { done(it); return }
        run({
            val data = read(open("still?file=${enc(file)}&size=$size", 15000))
            BitmapFactory.decodeByteArray(data, 0, data.size)
        }) { result ->
            result.getOrNull()?.let { stills.put(cacheKey, it) }
            done(result.getOrNull())
        }
    }

    /** A GIF's first frames, light enough for the watch's Wi-Fi, animated and looping. */
    private val anims = object : LruCache<String, ByteArray>(6 * 1024 * 1024) {
        override fun sizeOf(key: String, value: ByteArray) = value.size
    }

    fun anim(file: String, frames: Int, done: (android.graphics.drawable.Drawable?) -> Unit) {
        val cacheKey = "$file@$frames"
        val cached = anims.get(cacheKey)
        run({
            val data = cached ?: read(open("anim?file=${enc(file)}&frames=$frames", 30000))
            data to android.graphics.ImageDecoder.decodeDrawable(
                android.graphics.ImageDecoder.createSource(java.nio.ByteBuffer.wrap(data))) { decoder, _, _ ->
                decoder.allocator = android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE
            }
        }) { result ->
            val (data, drawable) = result.getOrNull() ?: (null to null)
            if (data != null) anims.put(cacheKey, data)
            drawable?.isFilterBitmap = false // sharp pixels, as on the frame
            (drawable as? android.graphics.drawable.AnimatedImageDrawable)?.apply {
                repeatCount = android.graphics.drawable.AnimatedImageDrawable.REPEAT_INFINITE
                start()
            }
            done(drawable)
        }
    }

    fun gallery(done: (Result<List<Category>>) -> Unit) = get("gallery") { result ->
        done(result.map { json ->
            val list = json.getJSONArray("categories")
            List(list.length()) { i ->
                val category = list.getJSONObject(i)
                val items = category.getJSONArray("items")
                Category(category.getString("name"), List(items.length()) { j ->
                    val item = items.getJSONObject(j)
                    Gif(item.getString("file"), item.optString("title", item.getString("file")))
                }, category.optBoolean("hidden"))
            }.also { categories = it }
        })
    }

    fun enc(text: String): String = URLEncoder.encode(text, "UTF-8").replace("+", "%20")
}

fun JSONArray.objects(): List<JSONObject> = List(length()) { getJSONObject(it) }
