# PhotoSpruce 1.0 for TestFlight

The iPhone and iPad app uses one iOS record with the bundle ID
`com.stephencrampton.PhotoSpruce.mobile`. Keep that ID for updates. Confirm
the selected team has an active [Apple Developer Program membership](https://developer.apple.com/account/).
A Personal Team can run development builds but cannot distribute to testers.

## Build and verify

Run from the repository root on an Apple Silicon Mac with Xcode, an iOS
simulator runtime, iPhone and iPad simulators and uv. Increase the build
number for each upload.

```sh
make check
make test-mobile test-album
make ios-archive BUILD_NUMBER=6
```

The archive target signs locally with the team selected in Xcode. It checks
the app signature, device families, privacy purpose strings, license notices, privacy manifests,
framework identities and Python import paths. It does not upload anything.
Keep a copy of each uploaded archive and its symbols outside `build/` before
running `make clean`.

The pinned OpenCV wheel needs its build-only search path replaced with a
framework identity. Recheck this packaging step and the privacy reasons in
`ios/embed.py` when updating dependencies. Generate the archive's privacy
report in Xcode. The app uses local file metadata, elapsed time and available
storage for processing and saving images. The mobile build excludes OpenSSL
and disables encrypted ZIP support in the bundled Python standard library.
NumPy reads the unencrypted AI weights locally. Reassess
`ITSAppUsesNonExemptEncryption` when changing the packaged dependencies or
adding features that use encryption.

## External beta

The custom license field is optional. The [TestFlight terms](https://www.apple.com/legal/internet-services/itunes/testflight/)
cover beta use. Keep the project's MIT license and bundled dependency notices
in the app independently of the tester agreement.

1. Use the PhotoSpruce iOS record in [App Store Connect](https://appstoreconnect.apple.com/apps).
   Its primary language is English (United States). Xcode uses
   `com.stephencrampton.PhotoSpruce.mobile` for both the bundle ID and SKU.
2. Open `build/PhotoSpruce-6.xcarchive` in Xcode Organizer. Validate it, then
   choose **Distribute App → App Store Connect** using automatic signing.
   **TestFlight Internal Only** excludes external friends.
3. Once processed, check the build number and resolve any warnings. Enter
   the beta feedback address, private review contact details and the text
   below. No sign-in is required. Confirm the privacy policy in the app
   matches the release build. Test on a real device before inviting friends.
4. Use the existing **Friends** external group. Add the processed build and
   submit it for TestFlight Beta App Review. Once approved, check the
   [public link](https://developer.apple.com/help/app-store-connect/test-a-beta-version/invite-external-testers/)
   on a second device. Anyone with the link may join up to the tester limit.
   This leaves the public App Store listing unpublished.

## Beta description

PhotoSpruce adjusts light, colour and detail on your iPhone or iPad.
Try the park bench photo from the PhotoSpruce README or choose one of your
own. Drag the divider to see how the edit changes faces and softens grain.
Save only the copies you want. No account or photo upload required.

## What to test

Try Adaptive on a portrait, a group and an outdoor scene. Does the scene label
fit? Compare Fine Detail and Conservative on grass or hair, with and without
AI 2×. Under Choose Album, turn on Guide with samples. Adjust the lighting and
check whether the settings work across a mixed selection. Save a copy of one of your own
photos and check its camera, date and location in Photos. Copies can include GPS coordinates.
Use TestFlight feedback to tell us your device, which settings you used and
what looked wrong. Please leave private photos out of feedback screenshots.

## Beta review notes

Choose Photo opens the system picker. Choose a still photo, tap Enhance Photo
and compare the result. If the original is kept, try a darker photo. Save a
Copy requests permission to add photos. Choose Album offers multi-selection
through the picker. Show My Albums requests full access to list albums.
The hand icon opens the privacy policy. The bundled OpenCV library references
camera APIs, so the app includes a camera usage description. PhotoSpruce
does not request camera access.

The SwiftUI app runs an isolated, bundled Python interpreter with packaged
native libraries and fixed local models. No code or models are downloaded.
Face detection checks detail without identifying people. Photos may fetch
iCloud originals. Keep the app open during processing. Inputs are limited to
26 MP or 13 MP for AI 2×. Live Photos export as still images.
