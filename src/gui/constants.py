"""UI constants for Simple Rekordbox Converter (no TCC / no ConverterApp)."""

from __future__ import annotations

from gui_prefs import default_output_paths

DEFAULT_WAV_DIR, DEFAULT_OUTPUT = default_output_paths(documents_accessible=True)
FALLBACK_WAV_DIR, FALLBACK_OUTPUT = default_output_paths(documents_accessible=False)
SEARCH_PLACEHOLDER = "Search playlists…"
TRACK_SEARCH_PLACEHOLDER = "Search tracks…"
SCANNING_BIT_DEPTH = "Scanning bit depth…"
LOADING_XML = "Loading XML…"
# Shown over the empty tracklist.
TRACKLIST_FIRST_RUN_HINT = (
    "1. In Rekordbox, choose File → Export Collection in xml format.\n"
    "2. Choose that file with Browse… next to Rekordbox XML.\n"
    "3. Select playlists, then click Convert."
)
TRACKLIST_SELECT_HINT = "Select a playlist to see its tracks."
TRACKLIST_NO_MATCH_HINT = "No tracks match “{query}”."
TRACKLIST_NO_TRACKS_HINT = "The selected playlists have no tracks to convert."
# Beside a disabled Convert button: why it cannot run yet.
CONVERT_NEEDS_XML = "Choose a Rekordbox XML export first."
CONVERT_XML_FAILED = "That XML did not load: choose another, or Refresh to retry."
CONVERT_NEEDS_PLAYLIST = "Select a playlist to convert."
CONVERT_UNKNOWN_ONLY = (
    "“Unknown” lists tracks that are in no playlist; select another playlist."
)
CONVERT_NEEDS_TRACK = "Select at least one track."
CONVERT_AMBIGUOUS = (
    "Two playlists in one folder are named “{name}”: rename one in Rekordbox "
    "and export again."
)
CONVERT_DUPLICATE_NAMES = (
    "Selected playlists share a name: “{names}”. Select only one of each."
)
CONVERT_BAD_OUTPUT_FOLDER = "Choose a usable output folder."

# Tracklist playlist-group highlight when any of its tracks are selected
# (darker than the Treeview selection blue used on leaf rows).
TRACKLIST_HEADER_TAG = "playlist_header"
TRACKLIST_HEADER_SELECTED_TAG = "playlist_header_selected"
TRACKLIST_HEADER_SELECTED_BG = "#0a2f55"
TRACKLIST_HEADER_SELECTED_FG = "#ffffff"
APP_LOGO_NAME = "rpc-logo-white.png"
EDIT_BUTTON = "Manage converted library…"
EDIT_TITLE = " — Managing converted library"
EDIT_STATUS = "Managing the converted library — Save or Cancel when done."
EDIT_BANNER = (
    "You are managing the converted library. Nothing changes until you click Save."
)
# Dark on amber: readable in light and dark mode.
EDIT_BANNER_BG = "#f2c14e"
EDIT_BANNER_FG = "#241a00"
MENU_REPEAT_SECONDS = 0.25
XML_SEARCH_TIMEOUT_SECONDS = 30.0
XML_SEARCHING = "Searching for Rekordbox XML…"
XML_SEARCH_NONE = (
    "No Rekordbox XML found in Documents or at the top of your home folder. "
    "Browse… to it, or export one first (Rekordbox: File → Export Collection "
    "in xml format)."
)
XML_SEARCH_FOUND = "Found and loaded {path}"

UI_QUEUE_POLL_MS = 30
APP_WINDOW_ICON_NAME = "rpc-logo-white-256.png"
BIT_DEPTH_24_TOOLTIP = (
    "This is a maximum, not a target. "
    "16-bit tracks are not upconverted to 24-bit."
)
SAMPLE_RATE_48_TOOLTIP = (
    "This is a maximum, not a target. "
    "44.1 kHz tracks are not upconverted to 48 kHz."
)
BIT_DEPTH_LABELS = {"16": "16-bit", "24": "24-bit"}
SAMPLE_RATE_LABELS = {"44100": "44.1 kHz", "48000": "48 kHz"}
BIT_DEPTH_FROM_LABEL = {label: value for value, label in BIT_DEPTH_LABELS.items()}
SAMPLE_RATE_FROM_LABEL = {label: value for value, label in SAMPLE_RATE_LABELS.items()}
CANCELLED_STATUS_CLEAR_MS = 3000
SEARCH_DEBOUNCE_MS = 200
WAV_DIR_VALIDATE_DEBOUNCE_MS = 300
# Playlist column of the browser paned window (tracklist gets the rest).
BROWSER_PLAYLIST_SASH_RATIO = 0.33
BROWSER_PLAYLIST_MAX_WIDTH = 320
