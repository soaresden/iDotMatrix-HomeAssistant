package org.idotmatrix.watch

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import org.json.JSONObject

/** The frame at a glance: screen on/off, brightness, planning, routines, and the way to the gallery. */
class MainActivity : Activity() {
    private val handler = Handler(Looper.getMainLooper())
    private val refresh = object : Runnable {
        override fun run() {
            load()
            handler.postDelayed(this, 10000)
        }
    }

    private lateinit var status: TextView
    private lateinit var power: Button
    private lateinit var brightness: TextView
    private lateinit var slider: SeekBar
    private var sliding = false
    private lateinit var planning: Button
    private lateinit var playing: LinearLayout
    private lateinit var routines: LinearLayout
    private var state: JSONObject? = null
    private var routineKey = ""
    private var busy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Api.load(this)
        intent?.getStringExtra("url")?.let { url -> Api.save(this, url, intent.getStringExtra("key") ?: "") }
        val (_, column) = Ui.page(this)

        column.addView(Ui.text(this, "Pixel Studio", 16f, bold = true, color = Ui.ACCENT))
        status = Ui.text(this, if (Api.configured) "…" else "À configurer depuis le PC", 13f)
        column.addView(status)

        power = Ui.button(this, "⏻") { act(JSONObject().put("do", if (screenOn()) "off" else "on")) }
        val reset = Ui.button(this, "🔄") {
            status.text = "Réinitialisation… (jusqu'à 2 min)"
            act(JSONObject().put("do", "reset"))
        }
        column.addView(Ui.row(this, power, reset))

        brightness = Ui.text(this, "Luminosité", 13f)
        column.addView(brightness)
        // 5 to 100 %, by 5, as the Studio's slider; sent when the finger lets go.
        slider = SeekBar(this).apply {
            max = 19
            progressTintList = android.content.res.ColorStateList.valueOf(Ui.ACCENT)
            thumbTintList = android.content.res.ColorStateList.valueOf(Ui.ACCENT)
            val pad = Ui.dp(this@MainActivity, 14)
            setPadding(pad, pad, pad, pad)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(bar: SeekBar, value: Int, fromUser: Boolean) {
                    if (fromUser) brightness.text = "Luminosité ${percent(value)} %"
                }
                override fun onStartTrackingTouch(bar: SeekBar) { sliding = true }
                override fun onStopTrackingTouch(bar: SeekBar) {
                    sliding = false
                    val next = percent(bar.progress)
                    state?.put("brightness", next)
                    act(JSONObject().put("do", "brightness").put("percent", next))
                }
            })
        }
        column.addView(slider)

        planning = Ui.button(this, "📅 Planning") {
            act(JSONObject().put("do", "planning").put("enabled", !(state?.optBoolean("planning") ?: false)))
        }
        column.addView(planning)

        playing = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        playing.addView(Ui.row(this,
            Ui.button(this, "⏭ Suivant") { act(JSONObject().put("do", "next")) },
            Ui.button(this, "⏹ Stop") { act(JSONObject().put("do", "stop")) }))
        column.addView(playing)

        column.addView(Ui.button(this, "🖼  Galerie", 0xFF1F6F7A.toInt()) {
            startActivity(Intent(this, CategoriesActivity::class.java))
        })

        column.addView(Ui.text(this, "Routines", 13f, bold = true, color = Ui.ACCENT))
        routines = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        column.addView(routines)
        show()
    }

    override fun onResume() {
        super.onResume()
        if (Api.configured) handler.post(refresh)
    }

    override fun onPause() {
        handler.removeCallbacks(refresh)
        super.onPause()
    }

    private fun screenOn() = state?.optBoolean("screen_on", true) ?: true

    private fun load() {
        if (busy) return
        Api.get("state") { result ->
            result.onSuccess { state = it; show() }
                .onFailure { status.text = "⚠ ${it.message ?: "Home Assistant injoignable"}" }
        }
    }

    private fun act(body: JSONObject) {
        if (!Api.configured) return
        busy = true
        status.text = "…"
        Api.action(body) { result ->
            busy = false
            result.onSuccess {
                val result = it.optJSONObject("result")
                if (result?.optBoolean("powered_on") == true) Ui.toast(this, "Prise rallumée : le cadre démarre")
                else if (result?.optBoolean("power_cycled") == true) Ui.toast(this, "Prise coupée puis rallumée : le cadre redémarre")
            }.onFailure { Ui.toast(this, it.message ?: "Échec") }
            load()
        }
    }

    private fun percent(progress: Int) = (progress + 1) * 5

    private fun show() {
        val s = state ?: return
        val on = screenOn()
        val ble = s.optJSONObject("ble")
        val active = s.optString("active").takeIf { s.has("active") && !s.isNull("active") && it.isNotEmpty() }
        status.text = buildString {
            append(s.optString("display", "Cadre"))
            append(if (on) "\n" else "\nÉcran éteint")
            if (on) append(s.optString("active_name").takeIf { active != null && it.isNotEmpty() }?.let { "▶ $it" } ?: "Aucune routine")
            if (s.optString("plug") == "off") append("\n🔌 Prise éteinte")
            else if (ble != null && !ble.optBoolean("seen", true)) append("\n⚠ Introuvable en Bluetooth")
        }
        val warn = s.optString("plug") == "off" || (ble != null && !ble.optBoolean("seen", true))
        status.setTextColor(if (warn) Ui.WARN else 0xFFFFFFFF.toInt())
        power.text = if (on) "⏻ Éteindre" else "⏻ Allumer"
        Ui.recolor(power, if (on) Ui.OFF else Ui.ON)
        if (!s.isNull("brightness") && !sliding) {
            brightness.text = "Luminosité ${s.optInt("brightness")} %"
            slider.progress = (s.optInt("brightness") / 5 - 1).coerceIn(0, 19)
        }
        val planned = s.optBoolean("planning")
        planning.text = if (planned) "📅 Planning : activé" else "📅 Planning : arrêté"
        Ui.recolor(planning, if (planned) Ui.ON else Ui.CARD)
        playing.visibility = if (active != null) View.VISIBLE else View.GONE

        val list = s.optJSONArray("routines")?.objects() ?: emptyList()
        val key = list.joinToString("|") { it.optString("id") + it.optString("name") } + "#" + active
        if (key == routineKey) return
        routineKey = key
        routines.removeAllViews()
        if (list.isEmpty()) routines.addView(Ui.text(this, "Aucune routine", 12f))
        for (routine in list) {
            val id = routine.optString("id")
            val name = routine.optString("name", id)
            val current = id == active
            routines.addView(Ui.button(this, if (current) "▶ $name" else name, if (current) Ui.ON else Ui.CARD) {
                act(JSONObject().put("do", "start").put("routine_id", id))
            })
        }
    }
}
