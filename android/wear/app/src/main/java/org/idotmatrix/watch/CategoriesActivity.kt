package org.idotmatrix.watch

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.widget.LinearLayout

/** The gallery's folders, then its collections (★); folders hidden in the Studio behind 👁, as there. */
class CategoriesActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val (_, column) = Ui.page(this)
        column.addView(Ui.text(this, "Galerie", 16f, bold = true, color = Ui.ACCENT))
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val note = Ui.text(this, "Chargement…", 13f)
        column.addView(note)
        column.addView(list)
        Api.gallery { result ->
            result.onSuccess { categories ->
                note.text = "${categories.filter { !it.hidden }.sumOf { it.items.size }} images"
                val secret = mutableListOf<android.view.View>()
                categories.forEachIndexed { index, category ->
                    val button = Ui.button(this, (if (category.hidden) "🙈 " else "") + "${category.name}  (${category.items.size})") {
                        startActivity(Intent(this, GridActivity::class.java).putExtra("category", index))
                    }
                    if (category.hidden) { button.visibility = android.view.View.GONE; secret += button }
                    list.addView(button)
                }
                if (secret.isNotEmpty()) {
                    list.addView(Ui.button(this, "👁 Albums cachés (${secret.size})") { eye ->
                        val show = secret[0].visibility != android.view.View.VISIBLE
                        secret.forEach { it.visibility = if (show) android.view.View.VISIBLE else android.view.View.GONE }
                        eye.text = if (show) "🙈 Recacher" else "👁 Albums cachés (${secret.size})"
                    })
                }
            }.onFailure { note.text = "⚠ ${it.message}" }
        }
    }
}
