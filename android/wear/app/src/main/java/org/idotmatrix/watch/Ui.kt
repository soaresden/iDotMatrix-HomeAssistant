package org.idotmatrix.watch

import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.InputDevice
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import kotlin.math.roundToInt

/** Plain views sized for a round watch face; no library. */
object Ui {
    const val ACCENT = 0xFF4DD0E1.toInt()
    const val ON = 0xFF2E7D32.toInt()
    const val OFF = 0xFF8E2A2A.toInt()
    const val CARD = 0xFF26262C.toInt()
    const val WARN = 0xFFE0A000.toInt()

    fun dp(context: Context, value: Int) = (value * context.resources.displayMetrics.density).roundToInt()

    /** A scrolling column with room for the round edges, turned by the crown. */
    fun page(activity: Activity): Pair<ScrollView, LinearLayout> {
        val column = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            val side = dp(activity, 22)
            setPadding(side, dp(activity, 30), side, dp(activity, 46))
        }
        val scroll = ScrollView(activity).apply {
            isVerticalScrollBarEnabled = true
            setBackgroundColor(Color.BLACK)
            addView(column, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        }
        crown(scroll)
        activity.setContentView(scroll)
        return scroll to column
    }

    /** The crown (rotary input) scrolls the view. */
    fun crown(view: View) {
        view.isFocusableInTouchMode = true
        view.setOnGenericMotionListener { v, event ->
            if (event.action == MotionEvent.ACTION_SCROLL && event.isFromSource(InputDevice.SOURCE_ROTARY_ENCODER)) {
                val delta = -event.getAxisValue(MotionEvent.AXIS_SCROLL) * dp(v.context, 64)
                v.scrollBy(0, delta.roundToInt())
                true
            } else false
        }
        view.post { view.requestFocus() }
    }

    fun text(context: Context, value: String, size: Float = 14f, bold: Boolean = false, color: Int = Color.WHITE) =
        TextView(context).apply {
            text = value
            textSize = size
            setTextColor(color)
            gravity = Gravity.CENTER
            if (bold) typeface = Typeface.DEFAULT_BOLD
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                .apply { topMargin = dp(context, 4) }
        }

    fun button(context: Context, label: String, color: Int = CARD, onClick: (Button) -> Unit) =
        Button(context).apply {
            text = label
            isAllCaps = false
            textSize = 14f
            setTextColor(Color.WHITE)
            minHeight = dp(context, 44)
            minimumHeight = dp(context, 44)
            stateListAnimator = null
            background = GradientDrawable().apply { cornerRadius = dp(context, 22).toFloat(); setColor(color) }
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                .apply { topMargin = dp(context, 6) }
            setOnClickListener { onClick(this) }
        }

    /** Buttons side by side, sharing the width. */
    fun row(context: Context, vararg buttons: View) = LinearLayout(context).apply {
        orientation = LinearLayout.HORIZONTAL
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        buttons.forEachIndexed { i, b ->
            addView(b, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                topMargin = dp(context, 6)
                if (i > 0) marginStart = dp(context, 6)
            })
        }
    }

    fun recolor(view: View, color: Int) {
        (view.background as? GradientDrawable)?.setColor(color)
    }

    fun toast(context: Context, message: String) = Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
}
