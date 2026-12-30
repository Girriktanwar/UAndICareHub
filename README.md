# UAndICareHub

A free, open-source, offline medicine-information application built with Python and Kivy.

Our goal is to make medicine information accessible without paid subscriptions or a constant internet connection.

## Downloads

| Platform | Download |
|---|---|
| **Android** | [Download APK – v1.0.0](https://github.com/Girriktanwar/UAndICareHub/releases/tag/v1.0.0_Android) |
| **Windows** | [Download Windows Release](https://github.com/Girriktanwar/UAndICareHub/releases/tag/v1.0.0) |

### Android Installation

1. Download `UAndICareHub.apk` from the Android release.
2. Open the downloaded APK on your Android device.
3. Allow installation from your browser or file manager if prompted.
4. Tap Install and wait for installation to finish.
5. Open UAndICareHub.

**Compatibility:** Android 7.0 or newer, ARM64 devices.

### Windows Installation

Download the Windows release from the [Releases page](https://github.com/Girriktanwar/UAndICareHub/releases) and follow its included instructions.

## Features

- Offline Indian medicine database search
- Medicine names, manufacturers, prices and compositions
- Offline voice search using Vosk
- Locally stored medicine reminders
- Daily repeating reminders
- Notifications while the application is running
- Search history and export
- Medicine filters
- Dark and light themes

## Technology

- Python
- Kivy
- SQLite
- Vosk
- NumPy
- SciPy
- SoundDevice
- Plyer

## Running the Python Version

Install Python 3.12 and clone this repository:

```bash
git clone https://github.com/Girriktanwar/UAndICareHub.git
cd UAndICareHub
```

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it on Windows CMD:

```bat
.venv\Scripts\activate.bat
```

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Run the application:

```bash
python main.py
```

## Building

Install development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Build the Windows application:

```bash
pyinstaller --clean UAndICareHub.spec
```

The distributable application will be created inside `dist/UAndICareHub`.

## Reminder Limitations

Reminders are saved locally. The current scheduler checks reminders while the application is running.

Notifications are not guaranteed after the application is closed or when the operating system suspends or terminates it.

## Medical Disclaimer

UAndICareHub is an informational software project.

It does not diagnose conditions, prescribe medicines, recommend dosages or replace professional medical advice.

Medicine information may be incomplete, outdated or inaccurate. Always verify important information with a qualified healthcare professional.

## Privacy

The application is designed for offline use. Reminder and history data are stored locally.

## Third-Party Components

This project uses third-party datasets, models and software packages.

- Indian Medicine Dataset by JuniorAlive, licensed under MIT.
- Vosk Indian English speech recognition model, licensed under Apache 2.0.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attribution and licence details.

## Contributing

Contributions, suggestions and bug reports are welcome.

Please open an issue before making substantial changes.

## Licence

The original UAndICareHub application code is licensed under GNU GPL-3.0.

See [LICENSE](LICENSE).

Third-party components retain their respective licences.

---

**Made to make offline medicine information more accessible.**
