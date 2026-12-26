# buff_ur_life（輕日常）

An app for people who struggle with time management: write down everything on your mind,
let AI (Claude) turn it into a schedule, and look after a virtual pet while you get it done.

It runs on Windows, macOS, Android and iOS from one Python code base, built with
[BeeWare](https://beeware.org/) (Toga + Briefcase).

## What you need

- [Git](https://git-scm.com/downloads)
- [Python 3.14](https://www.python.org/downloads/) (the version we develop with)

And for the platform you want to run it on:

| To run on | You need |
| --- | --- |
| Windows | A Windows PC |
| macOS | A Mac with the Xcode command line tools (`xcode-select --install`) |
| Android | A Windows PC or a Mac, and an Android phone (Android 7.0 or newer). Briefcase downloads Java and the Android SDK for you (several GB) |
| iOS | A Mac with [Xcode](https://apps.apple.com/app/xcode/id497799835), opened once so it can install its iOS components |

## 1. Clone

```
git clone https://github.com/young922123/buff_ur_life.git
cd buff_ur_life
```

## 2. Set up

Windows (PowerShell):

```powershell
py -3.14 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install briefcase
```

macOS (Terminal):

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install briefcase
```

Do this once. In every new terminal after that, only run the activate line.

If PowerShell says that running scripts is disabled, run this and activate again. It only
affects the current window:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## 3. Build and run

The app is in the **inner** `buff_ur_life` folder, the one with `pyproject.toml`. Go there
first:

```
cd buff_ur_life
```

`build` makes the app and `run` starts it. The first build on each platform downloads what
it needs, so it takes longer.

### Windows

```powershell
briefcase build windows
briefcase run windows
```

Closing the window keeps the app in the system tray, so that reminders still arrive. To
quit, right-click its tray icon.

### macOS

```bash
briefcase build macOS
briefcase run macOS
```

### Android

1. On the phone, open Settings > About phone and tap **Build number** 7 times.
2. In Developer options, turn on **USB debugging**.
3. Plug the phone in with a USB cable and accept the prompt on its screen.
4. Run:

```
briefcase build android
briefcase run android
```

Choose your phone from the list.

### iOS

In the iPhone simulator:

```bash
briefcase build iOS
briefcase run iOS
```

On a real iPhone:

1. In Xcode's settings, add your Apple account and create an **Apple Development**
   certificate.
2. Connect the iPhone to the Mac with a cable, unlock it and tap **Trust**.
3. On the iPhone, turn on Settings > Privacy & Security > **Developer Mode**.
4. Run this, then choose your iPhone and your certificate:

```bash
briefcase run iOS -d
```

### After changing something

Replace `<platform>` with `windows`, `macOS`, `android` or `iOS`.

| What you changed | Command |
| --- | --- |
| Python code or pictures | `briefcase run <platform> -u` |
| `requires` in `pyproject.toml` | `briefcase run <platform> -r` |
| Java or widget layouts in `buff_ur_life/android/` | `briefcase build android`, then `briefcase run android` |
| Other settings in `pyproject.toml` | `briefcase create <platform>`, then build and run |

`-u` matters: without it, `run` starts the app with your old code. `briefcase create`
replaces the generated project in `build/`, including any edits you made there by hand.

On Windows and macOS, `briefcase dev` is quicker while you work: it runs the code directly,
without building.

## 4. Turn on the AI

The AI features need your own Claude API key. Create one in the
[Claude Console](https://platform.claude.com/) (usage is paid), then paste it into the app's
settings page (the gear on the home page). On a computer, you can set the
`ANTHROPIC_API_KEY` environment variable instead.

Never commit your API key. Without a key, you can still add tasks and events by hand.

## Accounts and friends

Login, cloud backup and friends use [Supabase](https://supabase.com/). The repository already
contains the settings for the project's shared server, so you don't need to do anything.

To use your own server:

1. Create a Supabase project.
2. Paste `buff_ur_life/supabase/schema.sql` into its SQL Editor and run it.
3. Under Authentication > Sign In / Providers > Email, turn off **Confirm email**.
4. Put your project's `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in both
   `buff_ur_life/src/.env` and `buff_ur_life/src/buff_ur_life/resources/supabase.env`.
   Use the publishable key, never the secret key.

## Tests

In the inner `buff_ur_life` folder:

```
briefcase dev --test
```

## Common problems

| Problem | Fix |
| --- | --- |
| `briefcase` is not recognized | Activate the environment again (step 2) |
| Briefcase can't find a configuration | Go into the inner folder, the one with `pyproject.toml` |
| The phone isn't listed | Check the USB debugging prompt on the phone, or try another cable |
| The app closes on the phone | Run `briefcase run android` again and read the log it prints |

`start.py` does not start the app. It is a separate script that uploads the project to make
a promo video.

## Where things are

| Path | Contents |
| --- | --- |
| `buff_ur_life/src/buff_ur_life/` | The app (`app.py` is the main file) |
| `buff_ur_life/src/buff_ur_life/ios.py`, `macos.py` | iPhone and Mac specific code |
| `buff_ur_life/android/` | Android notifications and home-screen widgets (Java) |
| `buff_ur_life/supabase/schema.sql` | Database setup |
| `buff_ur_life/tests/` | Tests |
| `buff_ur_life/tools/` | Scripts that prepare the artwork |
