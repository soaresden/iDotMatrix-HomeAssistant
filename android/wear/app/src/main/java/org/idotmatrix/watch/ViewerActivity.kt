package org.idotmatrix.watch

import android.app.Activity
import android.os.Bundle
import android.view.ViewGroup
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject

/** One GIF, animated, with the button that shows it on the frame; ◀ ▶ walk through its category. */
class ViewerActivity : Activity() {
    private lateinit var category: Category
    private var position = 0
    private lateinit var image: ImageView
    private lateinit var title: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        category = Api.categories.getOrNull(intent.getIntExtra("category", 0)) ?: run { finish(); return }
        position = intent.getIntExtra("item", 0)
        val (_, column) = Ui.page(this)
        val side = Ui.dp(this, 150)
        image = ImageView(this).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            setBackgroundColor(Ui.CARD)
            layoutParams = LinearLayout.LayoutParams(side, side).apply { topMargin = Ui.dp(this@ViewerActivity, 4) }
        }
        column.addView(image)
        title = Ui.text(this, "", 13f)
        column.addView(title)
        column.addView(Ui.row(this,
            Ui.button(this, "◀") { move(-1) },
            Ui.button(this, "▶") { move(1) }))
        column.addView(Ui.button(this, "📺 Sur le cadre", Ui.ON) { send() })
        show()
    }

    private fun move(delta: Int) {
        val count = category.items.size
        position = ((position + delta) % count + count) % count
        show()
    }

    private fun show() {
        val gif = category.items[position]
        title.text = "${gif.title}\n${position + 1} / ${category.items.size}"
        image.setImageDrawable(null)
        Api.still(gif.file, 192) { bitmap -> if (category.items[position] == gif && image.drawable == null) image.setImageBitmap(bitmap) }
        Api.anim(gif.file, 150) { drawable ->
            if (category.items[position] == gif && drawable != null) image.setImageDrawable(drawable)
        }
    }

    private fun send() {
        val gif = category.items[position]
        Ui.toast(this, "Envoi au cadre…")
        Api.action(JSONObject().put("do", "show").put("file", gif.file)) { result ->
            result.onSuccess {
                val seconds = it.optJSONObject("result")?.optDouble("estimate_s", 0.0) ?: 0.0
                Ui.toast(this, if (seconds > 2) "Sur le cadre dans ~${seconds.toInt()} s" else "Sur le cadre")
            }.onFailure { Ui.toast(this, it.message ?: "Échec") }
        }
    }
}
