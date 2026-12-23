import os
import sys
import site
import shutil
import sqlite3
import json
import threading
from functools import partial
from datetime import datetime
from contextlib import closing
from math import gcd

try:
    from plyer import notification
    NOTIFICATIONS_AVAILABLE = True
    NOTIFICATION_IMPORT_ERROR = ""
except Exception as error:
    notification = None
    NOTIFICATIONS_AVAILABLE = False
    NOTIFICATION_IMPORT_ERROR = str(error)

if site.USER_BASE is None:
    site.USER_BASE = sys.prefix

os.environ["KIVY_GL_BACKEND"] = "angle_sdl2"

AUDIO_AVAILABLE = True
AUDIO_IMPORT_ERROR = ""

try:
    import numpy as np
    import sounddevice as sd
    from scipy.signal import resample_poly
    from vosk import Model, KaldiRecognizer
except Exception as error:
    AUDIO_AVAILABLE = False
    AUDIO_IMPORT_ERROR = str(error)

from kivy.app import App
from kivy.clock import Clock
from kivy.uix.screenmanager import ScreenManager, Screen
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.scrollview import ScrollView
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.core.window import Window
from kivy.utils import platform as kivy_platform


PRIMARY_DARK = (0.08, 0.08, 0.08, 1)
PRIMARY_LIGHT = (0.97, 0.98, 0.96, 1)

TEXT_DARK = (0.85, 0.9, 0.7, 1)
TEXT_LIGHT = (0.04, 0.16, 0.08, 1)

ACCENT = (0.2, 0.6, 0.4, 1)

CARD_DARK = (0.18, 0.18, 0.18, 1)
CARD_LIGHT = (0.89, 0.93, 0.88, 1)

current_theme = "dark"
Window.clearcolor = PRIMARY_DARK

VOICE_RECOGNITION_RATE = 16000
VOICE_RECORD_SECONDS = 6

REQUIRED_MEDICINE_COLUMNS = {
    "id",
    "name",
    "price(₹)",
    "Is_discontinued",
    "manufacturer_name",
    "type",
    "pack_size_label",
    "short_composition1",
    "short_composition2"
}

voice_model = None
voice_model_lock = threading.Lock()


def get_theme():
    if current_theme == "dark":
        return {
            "bg": PRIMARY_DARK,
            "text": TEXT_DARK,
            "card": CARD_DARK,
            "hint": (0.65, 0.68, 0.60, 1),
            "button_text": TEXT_DARK
        }

    return {
        "bg": PRIMARY_LIGHT,
        "text": TEXT_LIGHT,
        "card": CARD_LIGHT,
        "hint": (0.30, 0.38, 0.32, 1),
        "button_text": TEXT_LIGHT
    }


def get_asset_path(filename):
    if hasattr(sys, "_MEIPASS"):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))

    return os.path.join(base_path, filename)


def database_has_medicine_table(path):
    if not os.path.isfile(path):
        return False

    try:
        with closing(sqlite3.connect(path, timeout=10)) as conn:
            check = conn.execute("PRAGMA quick_check").fetchone()

            if not check or check[0] != "ok":
                return False

            columns = conn.execute(
                "PRAGMA table_info(indian_medicine_data)"
            ).fetchall()

            found_columns = {row[1] for row in columns}

            return REQUIRED_MEDICINE_COLUMNS.issubset(found_columns)

    except (sqlite3.Error, OSError):
        return False


def get_database_path():
    app = App.get_running_app()

    if app:
        data_folder = app.user_data_dir
    else:
        data_folder = os.path.dirname(os.path.abspath(__file__))

    os.makedirs(data_folder, exist_ok=True)

    destination = os.path.join(data_folder, "uandicare.db")
    source = get_asset_path("uandicare.db")

    destination_valid = database_has_medicine_table(destination)

    if destination_valid:
        return destination

    source_valid = database_has_medicine_table(source)

    if source_valid:
        if os.path.abspath(source) == os.path.abspath(destination):
            raise RuntimeError(
                "The database beside the application is invalid. "
                "Replace it with a valid uandicare.db."
            )

        if os.path.exists(destination):
            backup = destination + ".backup_" + datetime.now().strftime(
                "%Y%m%d_%H%M%S"
            )

            try:
                shutil.copy2(destination, backup)
            except OSError:
                pass

            try:
                os.remove(destination)
            except OSError:
                pass

        try:
            shutil.copy2(source, destination)
        except OSError as error:
            raise RuntimeError(
                "The medicine database could not be copied into the "
                "application data folder: " + str(error)
            )

        if database_has_medicine_table(destination):
            return destination

        raise RuntimeError(
            "The bundled medicine database failed validation after copying."
        )

    if os.path.exists(destination):
        raise RuntimeError(
            "The database in the application data folder is invalid, "
            "and no valid bundled database was found. Keep a valid "
            "uandicare.db beside main.py or reinstall the application."
        )

    raise FileNotFoundError(
        "A valid uandicare.db was not found. Keep the database beside "
        "main.py or include it in the application package."
    )


def get_connection():
    return sqlite3.connect(get_database_path(), timeout=10)


def setup_database():
    db_path = get_database_path()

    if not database_has_medicine_table(db_path):
        raise RuntimeError(
            "The medicine database is missing required columns or is damaged."
        )

    with closing(sqlite3.connect(db_path, timeout=10)) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    medicine TEXT NOT NULL,
                    time TEXT NOT NULL
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    medicine TEXT NOT NULL,
                    searched_at TEXT NOT NULL
                )
            """)

            reminder_columns = {
                row[1] for row in conn.execute(
                    "PRAGMA table_info(reminders)"
                ).fetchall()
            }

            if "last_notified_date" not in reminder_columns:
                conn.execute(
                    "ALTER TABLE reminders ADD COLUMN last_notified_date TEXT"
                )

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_medicine_name
                ON indian_medicine_data(name)
            """)


def escape_like(value):
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def record_search(medicine_name):
    with closing(get_connection()) as conn:
        with conn:
            conn.execute(
                "INSERT INTO history (medicine, searched_at) VALUES (?, ?)",
                (
                    medicine_name,
                    datetime.now().isoformat(timespec="seconds")
                )
            )


def search_medicines(keyword, limit=40):
    keyword = keyword.strip()

    if not keyword:
        return []

    limit = max(1, min(int(limit), 500))
    escaped_keyword = escape_like(keyword)
    pattern = "%" + escaped_keyword + "%"
    prefix_pattern = escaped_keyword + "%"

    with closing(get_connection()) as conn:
        cursor = conn.execute("""
            SELECT id, name, "price(₹)", Is_discontinued,
                   manufacturer_name, type, pack_size_label,
                   short_composition1, short_composition2
            FROM indian_medicine_data
            WHERE name LIKE ? ESCAPE '\\'
               OR manufacturer_name LIKE ? ESCAPE '\\'
               OR short_composition1 LIKE ? ESCAPE '\\'
               OR short_composition2 LIKE ? ESCAPE '\\'
            ORDER BY
                CASE WHEN lower(name) = lower(?) THEN 0
                     WHEN lower(name) LIKE lower(?) ESCAPE '\\' THEN 1
                     ELSE 2 END,
                name
            LIMIT ?
        """, (
            pattern,
            pattern,
            pattern,
            pattern,
            keyword,
            prefix_pattern,
            limit
        ))

        return cursor.fetchall()


def filter_medicines(keyword, limit=100):
    keyword = keyword.strip().lower()

    if not keyword:
        return []

    limit = max(1, min(int(limit), 500))

    painkiller_terms = [
        "paracetamol", "acetaminophen", "ibuprofen", "diclofenac",
        "aceclofenac", "naproxen", "mefenamic acid", "etoricoxib",
        "celecoxib", "tramadol", "aspirin", "ketorolac",
        "nimesulide", "tapentadol", "indomethacin"
    ]

    category_filters = {
        "pain killer": painkiller_terms,
        "painkiller": painkiller_terms,
        "pain killers": painkiller_terms,
        "fever": [
            "paracetamol", "acetaminophen", "ibuprofen"
        ],
        "antibiotic": [
            "amoxicillin", "azithromycin", "cefixime", "cefpodoxime",
            "ciprofloxacin", "ofloxacin", "doxycycline", "metronidazole",
            "clavulanic acid", "cefuroxime", "levofloxacin"
        ],
        "antibiotics": [
            "amoxicillin", "azithromycin", "cefixime", "cefpodoxime",
            "ciprofloxacin", "ofloxacin", "doxycycline", "metronidazole",
            "clavulanic acid", "cefuroxime", "levofloxacin"
        ],
        "allergy": [
            "cetirizine", "levocetirizine", "fexofenadine",
            "loratadine", "desloratadine", "chlorpheniramine",
            "montelukast"
        ],
        "diabetes": [
            "metformin", "glimepiride", "gliclazide", "sitagliptin",
            "vildagliptin", "teneligliptin", "empagliflozin",
            "dapagliflozin", "insulin"
        ]
    }

    terms = category_filters.get(keyword)

    with closing(get_connection()) as conn:
        if terms:
            conditions = []
            parameters = []

            for term in terms:
                pattern = "%" + escape_like(term) + "%"

                conditions.append(
                    "(lower(coalesce(name, '')) LIKE ? ESCAPE '\\' "
                    "OR lower(coalesce(short_composition1, '')) "
                    "LIKE ? ESCAPE '\\' "
                    "OR lower(coalesce(short_composition2, '')) "
                    "LIKE ? ESCAPE '\\')"
                )

                parameters.extend([pattern, pattern, pattern])

            query = """
                SELECT id, name, "price(₹)", Is_discontinued,
                       manufacturer_name, type, pack_size_label,
                       short_composition1, short_composition2
                FROM indian_medicine_data
                WHERE """ + " OR ".join(conditions) + """
                ORDER BY name
                LIMIT ?
            """

            parameters.append(limit)
            cursor = conn.execute(query, parameters)

        else:
            pattern = "%" + escape_like(keyword) + "%"

            cursor = conn.execute("""
                SELECT id, name, "price(₹)", Is_discontinued,
                       manufacturer_name, type, pack_size_label,
                       short_composition1, short_composition2
                FROM indian_medicine_data
                WHERE lower(coalesce(name, '')) LIKE ? ESCAPE '\\'
                   OR lower(coalesce(short_composition1, '')) LIKE ? ESCAPE '\\'
                   OR lower(coalesce(short_composition2, '')) LIKE ? ESCAPE '\\'
                   OR lower(coalesce(manufacturer_name, '')) LIKE ? ESCAPE '\\'
                   OR lower(coalesce(type, '')) LIKE ? ESCAPE '\\'
                   OR lower(coalesce(pack_size_label, '')) LIKE ? ESCAPE '\\'
                ORDER BY name
                LIMIT ?
            """, (
                pattern,
                pattern,
                pattern,
                pattern,
                pattern,
                pattern,
                limit
            ))

        return cursor.fetchall()


def format_price(price):
    if price is None:
        return "Not listed"

    try:
        return "₹" + format(float(price), ".2f")
    except (TypeError, ValueError):
        return "Not listed"


def format_discontinued_status(value):
    normalized = str(value).strip().lower() if value is not None else ""

    if normalized in ("true", "1", "yes", "discontinued"):
        return "Discontinued"

    if normalized in ("false", "0", "no", "not discontinued"):
        return "Not marked discontinued"

    return "Status not listed"


def format_medicine(row):
    medicine_id, name, price, discontinued, manufacturer, medicine_type, pack, comp1, comp2 = row

    composition_parts = []

    for part in (comp1, comp2):
        if part is not None:
            cleaned = str(part).strip()

            if cleaned:
                composition_parts.append(cleaned)

    composition = " + ".join(composition_parts)

    if not composition:
        composition = "Composition not listed"

    return (
        f"{name or 'Name not listed'}\n"
        f"Price: {format_price(price)}\n"
        f"Manufacturer: {manufacturer or 'Not listed'}\n"
        f"Type: {medicine_type or 'Not listed'}\n"
        f"Pack: {pack or 'Not listed'}\n"
        f"Composition: {composition}\n"
        f"Dataset status: {format_discontinued_status(discontinued)}"
    )


def make_result_label(text, theme, height=190):
    label = Label(
        text=text,
        color=theme["text"],
        size_hint_y=None,
        height=height,
        halign="left",
        valign="top",
        padding=(8, 8)
    )

    label.bind(size=label.setter("text_size"))

    return label


def make_button(text, theme, height=50, background=None):
    return Button(
        text=text,
        size_hint_y=None,
        height=height,
        background_normal="",
        background_down="",
        background_color=background if background else theme["card"],
        color=(1, 1, 1, 1) if background else theme["button_text"],
        font_size=16
    )


def make_text_input(hint, theme, height=50, multiline=False):
    return TextInput(
        hint_text=hint,
        multiline=multiline,
        size_hint_y=None,
        height=height,
        background_color=theme["card"],
        foreground_color=theme["text"],
        hint_text_color=theme["hint"],
        cursor_color=theme["text"],
        padding=(10, 12)
    )


def show_message(grid, message, theme):
    grid.clear_widgets()
    grid.add_widget(make_result_label(message, theme, 65))


def request_android_notification_permission():
    if kivy_platform != "android":
        return

    try:
        from jnius import autoclass
        from android.permissions import request_permissions

        version = autoclass("android.os.Build$VERSION")

        if int(version.SDK_INT) >= 33:
            request_permissions(["android.permission.POST_NOTIFICATIONS"])
    except Exception as error:
        print("Notification permission request failed:", error)


def send_notification(title, message):
    if not NOTIFICATIONS_AVAILABLE:
        return False, (
            "Notifications unavailable. Install Plyer: pip install plyer. "
            + NOTIFICATION_IMPORT_ERROR
        )

    try:
        notification.notify(
            title=title,
            message=message,
            app_name="UAndICareHub",
            timeout=10
        )
        return True, "Notification sent. Check your device notification settings if it is not visible."
    except Exception as error:
        return False, "Notification failed: " + str(error)


def parse_reminder_time(value):
    if not value:
        return None

    for time_format in ("%I:%M %p", "%H:%M"):
        try:
            return datetime.strptime(str(value).strip().upper(), time_format).time()
        except ValueError:
            continue

    return None


class DashboardScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def build_ui(self):
        self.clear_widgets()
        theme = get_theme()

        layout = BoxLayout(
            orientation="vertical",
            padding=20,
            spacing=12
        )

        top_layout = BoxLayout(
            size_hint_y=None,
            height=130,
            spacing=8,
            padding=(10, 0)
        )

        logo_path = get_asset_path("uandicarehub_logo.png")

        if not os.path.exists(logo_path):
            logo_path = get_asset_path("u_and_icarehub_logo.jpg")

        if os.path.exists(logo_path):
            logo = Image(
                source=logo_path,
                size_hint=(None, 1),
                width=115,
                fit_mode="contain"
            )
            top_layout.add_widget(logo)

        title = Label(
            text="UAndICareHub",
            font_size=29,
            color=theme["text"],
            bold=True,
            halign="left",
            valign="middle"
        )

        title.bind(size=title.setter("text_size"))
        top_layout.add_widget(title)
        layout.add_widget(top_layout)

        buttons = [
            ("Search", "search"),
            ("Reminders", "reminders"),
            ("Filters", "filters"),
            ("History", "history"),
            ("Voice Search", "voice"),
            ("Toggle Theme", "toggle")
        ]

        for text, screen_name in buttons:
            button = make_button(text, theme)

            if screen_name == "toggle":
                button.bind(on_press=self.toggle_theme)
            elif screen_name == "voice":
                button.bind(on_press=self.voice_search)
            else:
                button.bind(
                    on_press=self.make_navigate_callback(screen_name)
                )

            layout.add_widget(button)

        disclaimer = Label(
            text="Medicine information is for reference only, not diagnosis or treatment.",
            color=theme["hint"],
            font_size=11,
            size_hint_y=None,
            height=35,
            halign="center",
            valign="middle"
        )

        disclaimer.bind(size=disclaimer.setter("text_size"))
        layout.add_widget(disclaimer)

        self.add_widget(layout)

    def make_navigate_callback(self, screen_name):
        def callback(instance):
            self.manager.current = screen_name

        return callback

    def toggle_theme(self, instance):
        global current_theme

        for screen in self.manager.screens:
            if hasattr(screen, "cancel_voice_search"):
                screen.cancel_voice_search()

        current_theme = "light" if current_theme == "dark" else "dark"
        Window.clearcolor = get_theme()["bg"]

        for screen in self.manager.screens:
            if hasattr(screen, "build_ui"):
                screen.build_ui()

    def voice_search(self, instance):
        self.manager.current = "search"

        search_screen = self.manager.get_screen("search")
        search_screen.start_voice_search()


class SearchScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.voice_running = False
        self.voice_result = ""
        self.voice_error = ""
        self.voice_cancel_event = None

        self.build_ui()

    def on_pre_leave(self, *args):
        self.cancel_voice_search()

    def go_back(self, instance):
        self.manager.current = "dashboard"

    def cancel_voice_search(self):
        cancel_event = self.voice_cancel_event

        if cancel_event is not None:
            cancel_event.set()

        if self.voice_running and AUDIO_AVAILABLE:
            try:
                sd.stop()
            except Exception:
                pass

        self.voice_running = False

        if hasattr(self, "voice_status"):
            self.voice_status.text = "Voice search stopped."

    def start_voice_search(self, instance=None):
        if self.voice_running:
            return

        if not AUDIO_AVAILABLE:
            self.voice_status.text = (
                "Voice search unavailable: " + AUDIO_IMPORT_ERROR
            )
            return

        self.voice_running = True
        self.voice_result = ""
        self.voice_error = ""

        cancel_event = threading.Event()
        self.voice_cancel_event = cancel_event

        self.voice_status.text = "Preparing voice search..."

        worker = threading.Thread(
            target=self.voice_worker,
            args=(cancel_event,),
            daemon=True
        )

        worker.start()

    def get_input_device(self):
        default_device = sd.default.device

        try:
            input_device = default_device[0]
        except Exception:
            input_device = None

        if input_device is not None and int(input_device) >= 0:
            info = sd.query_devices(int(input_device), "input")

            if info.get("max_input_channels", 0) > 0:
                return int(input_device), info

        devices = sd.query_devices()

        for index, info in enumerate(devices):
            if info.get("max_input_channels", 0) > 0:
                return index, info

        raise RuntimeError(
            "No microphone input device was found. Connect or enable a microphone."
        )

    def voice_worker(self, cancel_event):
        global voice_model

        try:
            with voice_model_lock:
                if voice_model is None:
                    model_path = get_asset_path(
                        os.path.join(
                            "models",
                            "vosk-model-small-en-in-0.4"
                        )
                    )

                    if not os.path.isdir(model_path):
                        raise FileNotFoundError(
                            "Vosk model folder not found: " + model_path
                        )

                    voice_model = Model(model_path)

            if cancel_event.is_set():
                Clock.schedule_once(
                    partial(self.finish_voice_search, cancel_event),
                    0
                )
                return

            device_index, device_info = self.get_input_device()

            sample_rate = int(device_info.get("default_samplerate", 0))

            if sample_rate <= 0:
                raise RuntimeError(
                    "The selected microphone did not report a valid sample rate."
                )

            channels = 1

            Clock.schedule_once(
                partial(self.show_listening_status, cancel_event),
                0
            )

            audio = sd.rec(
                int(VOICE_RECORD_SECONDS * sample_rate),
                samplerate=sample_rate,
                channels=channels,
                device=device_index,
                dtype="int16"
            )

            sd.wait()

            if cancel_event.is_set():
                self.voice_result = ""
                self.voice_error = ""
            else:
                divisor = gcd(sample_rate, VOICE_RECOGNITION_RATE)
                up_factor = VOICE_RECOGNITION_RATE // divisor
                down_factor = sample_rate // divisor

                audio_16k = resample_poly(
                    audio[:, 0],
                    up_factor,
                    down_factor
                )

                audio_16k = np.clip(
                    audio_16k,
                    -32768,
                    32767
                ).astype(np.int16)

                recognizer = KaldiRecognizer(
                    voice_model,
                    VOICE_RECOGNITION_RATE
                )

                recognizer.AcceptWaveform(audio_16k.tobytes())
                result = json.loads(recognizer.FinalResult())

                self.voice_result = result.get("text", "").strip()
                self.voice_error = ""

        except Exception as error:
            if cancel_event.is_set():
                self.voice_result = ""
                self.voice_error = ""
            else:
                self.voice_result = ""
                self.voice_error = str(error)

        finally:
            if AUDIO_AVAILABLE:
                try:
                    sd.stop()
                except Exception:
                    pass

            Clock.schedule_once(
                partial(self.finish_voice_search, cancel_event),
                0
            )

    def show_listening_status(self, cancel_event, dt):
        if cancel_event.is_set():
            return

        if self.voice_cancel_event is not cancel_event:
            return

        self.voice_status.text = (
            "Listening... Speak now. Recording for "
            + str(VOICE_RECORD_SECONDS) + " seconds."
        )

    def finish_voice_search(self, cancel_event, dt):
        if self.voice_cancel_event is not cancel_event:
            return

        self.voice_running = False

        if cancel_event.is_set():
            self.voice_status.text = "Voice search stopped."
            return

        if self.voice_error:
            self.voice_status.text = "Voice search error: " + self.voice_error
            return

        recognised_text = self.voice_result

        if not recognised_text:
            self.voice_status.text = (
                "No speech recognised. Try speaking clearly and again."
            )
            return

        prefixes = [
            "search for ",
            "search ",
            "find ",
            "show me ",
            "show "
        ]

        for prefix in prefixes:
            if recognised_text.lower().startswith(prefix):
                recognised_text = recognised_text[len(prefix):].strip()
                break

        self.input.text = recognised_text
        self.voice_status.text = "Recognised: " + recognised_text
        self.search_medicine(None)

    def search_medicine(self, instance):
        keyword = self.input.text.strip()

        if not keyword:
            show_message(
                self.result_grid,
                "Enter a medicine name or composition.",
                get_theme()
            )
            return

        try:
            results = search_medicines(keyword)
            record_search(keyword)
        except (sqlite3.Error, OSError, RuntimeError) as error:
            show_message(
                self.result_grid,
                "Database error: " + str(error),
                get_theme()
            )
            return

        self.result_grid.clear_widgets()

        if not results:
            self.result_grid.add_widget(
                make_result_label(
                    "No matching medicines found.",
                    get_theme(),
                    65
                )
            )
            return

        for row in results:
            self.result_grid.add_widget(
                make_result_label(
                    format_medicine(row),
                    get_theme()
                )
            )

    def build_ui(self):
        self.clear_widgets()
        theme = get_theme()

        layout = BoxLayout(
            orientation="vertical",
            padding=20,
            spacing=10
        )

        self.input = make_text_input(
            "Search medicine, brand or composition...",
            theme
        )

        search_button = make_button(
            "Search Database",
            theme,
            background=ACCENT
        )
        search_button.bind(on_press=self.search_medicine)

        voice_button = make_button(
            "Start Voice Search",
            theme
        )
        voice_button.bind(on_press=self.start_voice_search)

        self.voice_status = Label(
            text="Voice search ready.",
            color=theme["text"],
            size_hint_y=None,
            height=45,
            halign="left",
            valign="middle"
        )
        self.voice_status.bind(
            size=self.voice_status.setter("text_size")
        )

        self.result_grid = GridLayout(
            cols=1,
            size_hint_y=None,
            spacing=8,
            padding=5
        )
        self.result_grid.bind(
            minimum_height=self.result_grid.setter("height")
        )

        scroll = ScrollView()
        scroll.add_widget(self.result_grid)

        back_button = make_button(
            "Back",
            theme,
            height=40
        )
        back_button.bind(on_press=self.go_back)

        layout.add_widget(self.input)
        layout.add_widget(search_button)
        layout.add_widget(voice_button)
        layout.add_widget(self.voice_status)
        layout.add_widget(scroll)
        layout.add_widget(back_button)

        self.add_widget(layout)


class ReminderScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def on_pre_enter(self, *args):
        self.refresh_reminders()

    def go_back(self, instance):
        self.manager.current = "dashboard"

    def save_reminder(self, instance):
        name = self.med.text.strip()
        reminder_time = self.time.text.strip()

        if not name or not reminder_time:
            self.status.text = "Please enter both fields."
            return

        parsed_time = None

        for time_format in ("%I:%M %p", "%H:%M"):
            try:
                parsed_time = datetime.strptime(
                    reminder_time.upper(),
                    time_format
                )
                break
            except ValueError:
                continue

        if parsed_time is None:
            self.status.text = (
                "Enter a valid time, e.g. 08:00 AM or 20:00."
            )
            return

        normalized_time = parsed_time.strftime("%I:%M %p")

        try:
            with closing(get_connection()) as conn:
                with conn:
                    conn.execute(
                        "INSERT INTO reminders (medicine, time) VALUES (?, ?)",
                        (name, normalized_time)
                    )

            self.status.text = (
                "Daily reminder saved. It will notify while UAndICareHub is running."
            )
            self.med.text = ""
            self.time.text = ""
            self.refresh_reminders()

        except (sqlite3.Error, OSError, RuntimeError) as error:
            self.status.text = "Could not save reminder: " + str(error)

    def delete_reminder(self, reminder_id, instance):
        try:
            with closing(get_connection()) as conn:
                with conn:
                    conn.execute(
                        "DELETE FROM reminders WHERE id = ?",
                        (reminder_id,)
                    )

            self.status.text = "Reminder deleted."
            self.refresh_reminders()

        except (sqlite3.Error, OSError, RuntimeError) as error:
            self.status.text = "Could not delete reminder: " + str(error)

    def refresh_reminders(self):
        if not hasattr(self, "reminder_grid"):
            return

        self.reminder_grid.clear_widgets()
        theme = get_theme()

        try:
            with closing(get_connection()) as conn:
                records = conn.execute(
                    "SELECT id, medicine, time FROM reminders ORDER BY id DESC"
                ).fetchall()

        except (sqlite3.Error, OSError, RuntimeError) as error:
            self.reminder_grid.add_widget(
                make_result_label(
                    "Could not load reminders: " + str(error),
                    theme,
                    75
                )
            )
            return

        if not records:
            self.reminder_grid.add_widget(
                make_result_label(
                    "No saved reminders.",
                    theme,
                    60
                )
            )
            return

        for reminder_id, medicine, reminder_time in records:
            row_layout = BoxLayout(
                size_hint_y=None,
                height=65,
                spacing=8
            )

            reminder_label = Label(
                text=str(medicine) + "\n" + str(reminder_time),
                color=theme["text"],
                halign="left",
                valign="middle"
            )
            reminder_label.bind(
                size=reminder_label.setter("text_size")
            )

            delete_button = make_button(
                "Delete",
                theme,
                height=55,
                background=(0.55, 0.18, 0.18, 1)
            )
            delete_button.size_hint_x = None
            delete_button.width = 85
            delete_button.bind(
                on_press=partial(self.delete_reminder, reminder_id)
            )

            row_layout.add_widget(reminder_label)
            row_layout.add_widget(delete_button)
            self.reminder_grid.add_widget(row_layout)

    def build_ui(self):
        self.clear_widgets()
        theme = get_theme()

        layout = BoxLayout(
            orientation="vertical",
            padding=20,
            spacing=10
        )

        heading = Label(
            text="Medicine Reminders",
            font_size=24,
            color=theme["text"],
            size_hint_y=None,
            height=45
        )

        self.med = make_text_input("Medicine name", theme)
        self.time = make_text_input("Time (e.g. 08:00 AM)", theme)

        self.status = Label(
            text="",
            color=theme["text"],
            size_hint_y=None,
            height=50,
            halign="left",
            valign="middle"
        )
        self.status.bind(size=self.status.setter("text_size"))

        save_button = make_button("Save Daily Reminder", theme)
        save_button.bind(on_press=self.save_reminder)

        self.reminder_grid = GridLayout(
            cols=1,
            size_hint_y=None,
            spacing=8,
            padding=5
        )
        self.reminder_grid.bind(
            minimum_height=self.reminder_grid.setter("height")
        )

        scroll = ScrollView()
        scroll.add_widget(self.reminder_grid)

        back_button = make_button("Back", theme, height=40)
        back_button.bind(on_press=self.go_back)

        layout.add_widget(heading)
        layout.add_widget(self.med)
        layout.add_widget(self.time)
        layout.add_widget(save_button)
        layout.add_widget(self.status)
        layout.add_widget(scroll)
        layout.add_widget(back_button)

        self.add_widget(layout)
        self.refresh_reminders()


class HistoryScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def on_pre_enter(self, *args):
        self.refresh_history()

    def go_back(self, instance):
        self.manager.current = "dashboard"

    def refresh_history(self):
        if not hasattr(self, "history_grid"):
            return

        self.history_grid.clear_widgets()
        theme = get_theme()

        try:
            with closing(get_connection()) as conn:
                records = conn.execute(
                    "SELECT medicine, searched_at FROM history "
                    "ORDER BY id DESC LIMIT 50"
                ).fetchall()

        except (sqlite3.Error, OSError, RuntimeError) as error:
            self.history_grid.add_widget(
                make_result_label(
                    "Could not load history: " + str(error),
                    theme,
                    75
                )
            )
            return

        if records:
            for medicine, searched_at in records:
                self.history_grid.add_widget(
                    make_result_label(
                        str(medicine) + "\n" + str(searched_at),
                        theme,
                        65
                    )
                )
        else:
            self.history_grid.add_widget(
                make_result_label(
                    "No search history yet.",
                    theme,
                    60
                )
            )

    def build_ui(self):
        self.clear_widgets()
        theme = get_theme()

        layout = BoxLayout(
            orientation="vertical",
            padding=20,
            spacing=10
        )

        heading = Label(
            text="Search History",
            font_size=24,
            color=theme["text"],
            size_hint_y=None,
            height=45
        )

        self.history_grid = GridLayout(
            cols=1,
            size_hint_y=None,
            spacing=8,
            padding=8
        )
        self.history_grid.bind(
            minimum_height=self.history_grid.setter("height")
        )

        scroll = ScrollView()
        scroll.add_widget(self.history_grid)

        back_button = make_button("Back", theme, height=40)
        back_button.bind(on_press=self.go_back)

        layout.add_widget(heading)
        layout.add_widget(scroll)
        layout.add_widget(back_button)

        self.add_widget(layout)
        self.refresh_history()


class FilterScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def go_back(self, instance):
        self.manager.current = "dashboard"

    def apply_filter(self, instance):
        keyword = self.input.text.strip()

        if not keyword:
            show_message(
                self.result_grid,
                "Enter a composition, manufacturer or type.",
                get_theme()
            )
            return

        try:
            results = filter_medicines(keyword)
        except (sqlite3.Error, OSError, RuntimeError) as error:
            show_message(
                self.result_grid,
                "Database error: " + str(error),
                get_theme()
            )
            return

        self.result_grid.clear_widgets()

        if not results:
            self.result_grid.add_widget(
                make_result_label(
                    "No matching medicines found.",
                    get_theme(),
                    65
                )
            )
            return

        for row in results:
            self.result_grid.add_widget(
                make_result_label(
                    format_medicine(row),
                    get_theme()
                )
            )

    def build_ui(self):
        self.clear_widgets()
        theme = get_theme()

        layout = BoxLayout(
            orientation="vertical",
            padding=20,
            spacing=10
        )

        self.input = make_text_input(
            "Composition, manufacturer or medicine type...",
            theme
        )

        apply_button = make_button("Filter Database", theme)
        apply_button.bind(on_press=self.apply_filter)

        self.result_grid = GridLayout(
            cols=1,
            size_hint_y=None,
            spacing=8,
            padding=5
        )
        self.result_grid.bind(
            minimum_height=self.result_grid.setter("height")
        )

        scroll = ScrollView()
        scroll.add_widget(self.result_grid)

        back_button = make_button("Back", theme, height=40)
        back_button.bind(on_press=self.go_back)

        layout.add_widget(self.input)
        layout.add_widget(apply_button)
        layout.add_widget(scroll)
        layout.add_widget(back_button)

        self.add_widget(layout)


class UAndICareHub(App):

    def build(self):
        setup_database()

        Window.clearcolor = get_theme()["bg"]

        screen_manager = ScreenManager()

        screen_manager.add_widget(
            DashboardScreen(name="dashboard")
        )

        screen_manager.add_widget(
            SearchScreen(name="search")
        )

        screen_manager.add_widget(
            ReminderScreen(name="reminders")
        )

        screen_manager.add_widget(
            FilterScreen(name="filters")
        )

        screen_manager.add_widget(
            HistoryScreen(name="history")
        )

        return screen_manager

    def on_start(self):
        request_android_notification_permission()
        self.reminder_check_event = Clock.schedule_interval(
            self.check_due_reminders,
            15
        )
        self.check_due_reminders(0)

    def on_stop(self):
        event = getattr(self, "reminder_check_event", None)

        if event is not None:
            event.cancel()

    def check_due_reminders(self, dt):
        if not NOTIFICATIONS_AVAILABLE:
            return

        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        current_time = now.time().replace(second=0, microsecond=0)

        try:
            with closing(get_connection()) as conn:
                records = conn.execute(
                    "SELECT id, medicine, time, last_notified_date "
                    "FROM reminders ORDER BY id"
                ).fetchall()

            for reminder_id, medicine, reminder_time, last_notified_date in records:
                if last_notified_date == today:
                    continue

                scheduled_time = parse_reminder_time(reminder_time)

                if scheduled_time is None:
                    continue

                scheduled_time = scheduled_time.replace(
                    second=0,
                    microsecond=0
                )

                if current_time != scheduled_time:
                    continue

                success, message = send_notification(
                    "Medicine reminder",
                    "Reminder time for: " + str(medicine)
                )

                if success:
                    with closing(get_connection()) as conn:
                        with conn:
                            conn.execute(
                                "UPDATE reminders SET last_notified_date = ? "
                                "WHERE id = ?",
                                (today, reminder_id)
                            )
                else:
                    print(message)

        except (sqlite3.Error, OSError, RuntimeError) as error:
            print("Reminder scheduler error:", error)


if __name__ == "__main__":
    UAndICareHub().run()
