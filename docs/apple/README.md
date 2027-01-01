# Install PhotoSpruce on Apple devices

[Quick start](../../README.md) · [Mac app](#mac-app) · [Album processing](#enhance-an-album-on-iphone-or-ipad)

Build on a Mac. Download and unzip the whole repository or clone it with Git.
In Terminal, type `cd `, drag the PhotoSpruce repository folder into the window
and press Return. Stay online for the first build. Both apps include Python.

To try the [park bench photo](../benchmarks/fixtures/ParkBench.jpeg), open it
on your Mac or save it to Photos on your iPhone or iPad. After enhancing it,
drag the divider across the glasses and the raised hand. Compare the
[default edit](../benchmarks/fixtures/ParkBench-after.jpeg) with **Conservative**
if the shadows in the suits look too dark.

## First iPhone or iPad installation

1. Install [Xcode](https://developer.apple.com/xcode/) and open it. Accept the
   license and install iOS support when prompted. Under **Xcode → Settings →
   Locations**, choose this Xcode for **Command Line Tools**.
2. In **Xcode → Settings → Apple Accounts**, sign in with your Apple Account.
   A free Personal Team works for local testing.
3. Run `open ios/PhotoSpruce.xcodeproj`. Select the blue **PhotoSpruce** project,
   then the **PhotoSpruce** target. In **Signing & Capabilities**, enable
   automatic signing and select your team. Use a unique bundle identifier
   such as `com.yourname.photospruce` for your own copy. Keep the same ID for updates.
4. Connect an unlocked iPhone or iPad running iOS or iPadOS 17 or later by USB.
   Tap **Trust** if prompted. Select the device beside the **PhotoSpruce** scheme.
   Wait for Xcode to finish preparing it. If requested, enable
   [Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device/)
   under **Settings → Privacy & Security**, restart the device and confirm.
5. In Terminal, run `make ios-run`. It selects the connected device, lets Xcode
   register it and manage development signing, then installs and launches the app.
   You can also press **⌘R** in Xcode. Repeat either step to update the app.
6. Tap **Choose Photo**, select a still image, then **Enhance Photo**. Drag the
   divider or pinch to zoom. Tap **Save a Copy** and allow additions to Photos.
   **Original kept** means no extra image is saved.

### If the app won’t launch

- **Device unavailable** — Unlock it and check **Window → Devices and Simulators**
  in Xcode. With multiple devices, use the command printed for your device,
  such as `make ios-run DEVICE=your-device-identifier`.
- **Signing error** — Check the target’s team and bundle identifier. To supply
  both for one build without changing the project, use
  `make ios-run TEAM=YOURTEAMID BUNDLE_ID=com.yourname.photospruce`.
- **Untrusted Developer** — On the device, open **Settings → General → VPN &
  Device Management**. Trust only the developer account you used. Follow
  the prompts, then reopen PhotoSpruce.
- **Expired app** — [Personal Team profiles](https://developer.apple.com/help/account/basics/about-your-developer-account)
  expire after seven days. Reconnect and run `make ios-run` again.

## Choose a preset and adjust lighting on iPhone or iPad

**Adaptive** is the mobile default. The Python engine uses local face and person detection,
the spread of light and dark tones, and the amount of fine texture. It starts
gently on close portraits, keeps stronger small-face correction for people in a
wider scene and uses less smoothing for detailed scenes in good light.
These are estimates. Check the label under the photo and switch presets if
the result looks wrong.

Tap the preset name to choose **Conservative**, **Aggressive**, **Fine Detail**,
**Backlit** or **Low Light**. Try Fine Detail for grass and hair. It can also
retain more grain. **AI 2×** is optional with every preset.

Tap **Lighting** to change brightness, shadows or highlights. Sliders start at zero
and adjust the selected preset. Use **Show original**
to compare a single photo. Reset returns to the chosen preset’s starting values.
Choosing a new preset resets the sliders. Tap **Done**, then **Enhance Photo**
to apply the settings at full resolution. The small lighting preview skips AI 2×.
The final edit can differ as the engine checks full-size detail and grain.

## Enhance an album on iPhone or iPad

1. Tap **Choose Album** or the stack icon. Leave **Guide with samples** off for
   automatic processing or turn it on to tune the batch before starting.
   Choose a preset and optionally enable **AI 2×**. Tap **Show My Albums** and allow full Photos access to list
   albums and Favorites. You can also use **Select Multiple Photos** with the
   system picker without giving PhotoSpruce full library access.
2. Select your photos or tap an album. With guidance on, the app checks up to
   seven examples spread across the selection and shows up to three, favouring
   different subjects, lighting and textures. Use the arrows to compare samples.
   The sliders apply across the batch. With Adaptive they adjust each photo’s
   own settings. Tap **Enhance** to start or **Cancel** to go back.
3. Keep PhotoSpruce open. It processes one still image at
   a time and holds the originals and previews in temporary storage for review.
   Large albums need free space for these files. **Stop** finishes the current
   photo and keeps completed edits available for review.
4. Use the arrows and comparison menu to inspect the edits. All edits start
   selected. Tap **Include** to exclude or reselect an image, or **Deselect All**
   to pick just a few. Tap **Save** to write the selected copies. With album
   access these go into a new album ending in `– Enhanced`. Picker-only saves go
   to Photos. Closing without saving discards the temporary edits.

The mobile app accepts still images up to 26 megapixels, or 13 MP for AI 2×.
Both settings use the Mac app's [Python enhancement and evaluation code](../../photospruce/orchestration/automatic.py).
The engine checks regional tone, colour, noise, detail and faces. It can retry
at half strength, flag a result for review or keep the original. Processing
works offline once the photo is on the device. PhotoSpruce never needs an
image server. Photos may first need to fetch an iCloud original.

Edits to PNGs preserve transparency. JPEG and HEIC inputs produce JPEG copies.
Mobile copies retain available camera and lens details, exposure, capture time
and **GPS location**. Review location in Photos before sharing. Album saves also
use the source asset's date and location when Photos supplies them. The system
picker may omit information. Live Photo motion, embedded thumbnails, serial
numbers and maker notes are omitted. Apple ImageIO decodes HEIC on iOS, so
pixels may differ from Mac decoding even with identical settings.

## Mac app

1. Use an Apple Silicon Mac with macOS 14 or later. If you already have
   Xcode, skip to step 2. Otherwise run `xcode-select --install` and accept
   the Command Line Tools installer.
2. Run `make mac`. This installs uv if necessary, builds the app, checks the
   embedded engine and verifies the disk image. You can skip this step if
   you already have the DMG.
3. Run `open dist/PhotoSpruce.dmg` or double-click the DMG in Finder. Drag
   **PhotoSpruce** to **Applications**, eject the disk image and open the app.
4. Click **Open Photo** or **Open Folder**. Leave **Aggressive** selected or
   choose **Conservative** or **Adaptive**. Optionally turn on **AI 2×**. Click **Enhance Photo**
   or **Enhance Folder**. For Apple Photos, export the photos to a folder first.
5. Use the arrow keys to move between photos. Drag the divider in **Split**,
   or choose **Side by Side** and double-click to zoom. **Show in Finder**
   reveals the saved copy.

A folder named `Holiday` gets a sibling named `Holiday - Enhanced` with the
same subfolders. A single `ParkBench.jpeg` gets a copy named `ParkBench_enhanced.jpeg`.
Change **Save in** to pick another parent folder. Repeated runs add a number
to avoid overwriting earlier results. Edited HEIC and HEIF photos become JPEGs.
**Original kept** means the quality checks preferred an unchanged copy.
**Stop** keeps finished files. Use the [collection CLI](../cli/README.md#automatic-collections)
for resumable jobs.

The app uses [Quality processing](../cli/README.md#quality-processing) with automatic dehazing,
the bundled YuNet face detector and local filters. The optional neural restoration
models are available through Python. The DMG build is ad-hoc signed for local use.
Before distributing the app publicly, follow Apple's [Developer ID signing and notarization
workflow](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution).

## What matches across devices

Run `spruce auto "Family Photos" --correction adaptive` to use the mobile
default on Linux or macOS. The Mac interface and the CLI start with Aggressive.
For matching settings, the apps and CLI use the same Python correction, face
checks, review decisions and optional 2× enlargement. Edited copies retain available capture
details and GPS coordinates. The Mac and CLI save a complete folder with
unchanged files copied exactly. On iOS, you choose which edits to save to
Photos. Mobile has smaller image limits and uses Apple's HEIF decoder.
Processing time varies with the device. See [how we test this](../development/README.md#apple-checks).
