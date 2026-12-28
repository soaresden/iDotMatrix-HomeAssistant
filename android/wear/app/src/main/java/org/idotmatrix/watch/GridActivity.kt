package org.idotmatrix.watch

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.widget.AbsListView
import android.widget.BaseAdapter
import android.widget.GridView
import android.widget.ImageView

/** One folder or collection: three animated thumbnails a row; a tap opens the viewer. */
class GridActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val index = intent.getIntExtra("category", 0)
        val category = Api.categories.getOrNull(index) ?: run { finish(); return }
        val cell = Ui.dp(this, 52)
        val pixels = (cell * 1.0).toInt().coerceAtMost(192)

        val grid = GridView(this).apply {
            numColumns = 3
            stretchMode = GridView.STRETCH_COLUMN_WIDTH
            horizontalSpacing = Ui.dp(this@GridActivity, 4)
            verticalSpacing = Ui.dp(this@GridActivity, 4)
            setBackgroundColor(Color.BLACK)
            val side = Ui.dp(this@GridActivity, 30)
            setPadding(side, Ui.dp(this@GridActivity, 34), side, Ui.dp(this@GridActivity, 50))
            clipToPadding = false
            adapter = object : BaseAdapter() {
                override fun getCount() = category.items.size
                override fun getItem(position: Int) = category.items[position]
                override fun getItemId(position: Int) = position.toLong()
                override fun getView(position: Int, convertView: View?, parent: ViewGroup?): View {
                    val view = (convertView as? ImageView) ?: ImageView(this@GridActivity).apply {
                        layoutParams = AbsListView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, cell)
                        scaleType = ImageView.ScaleType.FIT_CENTER
                        setBackgroundColor(Ui.CARD)
                    }
                    val file = category.items[position].file
                    view.tag = file
                    view.setImageDrawable(null)
                    // The still at once, then the thumbnail comes alive.
                    Api.still(file, pixels) { bitmap ->
                        if (view.tag == file && bitmap != null && view.drawable == null) view.setImageBitmap(bitmap)
                        Api.anim(file, 40) { drawable -> if (view.tag == file && drawable != null) view.setImageDrawable(drawable) }
                    }
                    return view
                }
            }
            setOnItemClickListener { _, _, position, _ ->
                startActivity(Intent(this@GridActivity, ViewerActivity::class.java)
                    .putExtra("category", index).putExtra("item", position))
            }
        }
        Ui.crown(grid)
        setContentView(grid)
        Ui.toast(this, category.name)
    }
}
