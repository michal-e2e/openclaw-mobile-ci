// Experimental native comparator for the offline Threads journey.
package ai.openclaw.app.ui

import ai.openclaw.app.MainActivity
import ai.openclaw.app.extraAndroidScreenshotMode
import ai.openclaw.app.extraAndroidScreenshotScene
import android.accessibilityservice.AccessibilityServiceInfo
import android.content.Intent
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.runner.RunWith
import org.junit.Test
import java.io.File

@RunWith(AndroidJUnit4::class)
class SettingsJourneyTest {
  @Test
  fun settingsReturnsToThreads() {
    val start = SystemClock.elapsedRealtime()
    val instrumentation = InstrumentationRegistry.getInstrumentation()
    val context = instrumentation.targetContext
    instrumentation.uiAutomation.serviceInfo =
      instrumentation.uiAutomation.serviceInfo.apply {
        flags = flags or AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
      }
    val device = UiDevice.getInstance(instrumentation)
    val proof = File(context.cacheDir, "settings-proof.txt")
    fun mark(step: String) {
      proof.appendText(step + " " + (SystemClock.elapsedRealtime() - start) + "\n")
    }
    fun visible(selector: BySelector) =
      checkNotNull(device.wait(Until.findObject(selector), 8000L)) { "Missing $selector" }
    fun absent(selector: BySelector) {
      check(device.wait(Until.gone(selector), 8000L)) { "Still present $selector" }
    }
    fun drawer() {
      visible(By.desc("Show Sidebar")).click()
      visible(By.desc("Hide Sidebar"))
    }
    check(!proof.exists())
    mark("launch")
    context.startActivity(
      Intent(context, MainActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
        .putExtra(extraAndroidScreenshotMode, true)
        .putExtra(extraAndroidScreenshotScene, "home"),
    )
    visible(By.text("Overview"))
    mark("overview")
    drawer()
    visible(By.text("Threads")).click()
    absent(By.desc("Hide Sidebar"))
    visible(By.desc("Focus thread search"))
    mark("threads")
    drawer()
    visible(By.desc("Settings")).click()
    visible(By.desc("Search settings"))
    absent(By.desc("Hide Sidebar"))
    mark("settings")
    // The accessibility event can time out even when Back reached the right screen.
    val backEvent = device.pressBack()
    File(context.cacheDir, "back-event.txt").writeText(backEvent.toString())
    absent(By.desc("Search settings"))
    visible(By.desc("Focus thread search"))
    mark("back")
    drawer()
    visible(By.selected(true).hasDescendant(By.text("Threads")))
    mark("selected")
  }
}
