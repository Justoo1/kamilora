"""Limits and allowlists for Synapse attachments and reactions (ADR 0001 D2/D3)."""

# 4 MB keeps one upload request under nginx's 5 MB client_max_body_size with
# room for multipart overhead (infra/nginx/nginx.conf).
MAX_ATTACHMENT_BYTES = 4 * 1024 * 1024
MAX_ATTACHMENTS_PER_MESSAGE = 10
# Staged uploads never attached to a message are swept after this long.
STAGED_ATTACHMENT_TTL_HOURS = 24

# Type detected from the file's own bytes (libmagic, as core/file_validation
# does) → the extension the file is stored and offered under. Never SVG or
# HTML: either could run script if a browser rendered it.
ATTACHMENT_TYPES: dict[str, str] = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "text/csv": "csv",
    "text/plain": "txt",
}

# Some libmagic builds report Office files as a bare zip; trust the name's
# extension only in that one case, and only for these three.
OOXML_BY_EXT: dict[str, str] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

# Raster images only — shown inline as previews (with nosniff); everything
# else is served as a download.
INLINE_MIME_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}

# Word and Excel files open in the live editor when one is configured
# (COLLABORA_URL, see live_docs.py), and are then never served as a download.
EDITABLE_MIME_TYPES: dict[str, str] = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
}
# The editor posts saves server to server, so nginx's upload cap does not
# apply; an edited file may grow past the upload limit, up to this.
MAX_EDITED_BYTES = 25 * 1024 * 1024
# How long the editor's pass for one user and one file stays valid.
EDITOR_PASS_HOURS = 10
# Saves this close together belong to one editing session (one version).
EDIT_SESSION_GAP_MINUTES = 30
# The versions screen lists at most this many changes for one version.
MAX_CHANGE_BLOCKS = 300

# The curated reaction set (D3). The frontend picker reads it from the API.
REACTION_EMOJI: tuple[str, ...] = (
    "👍",
    "👎",
    "❤️",
    "😂",
    "😮",
    "😢",
    "😡",
    "🎉",
    "🙏",
    "👏",
    "🔥",
    "✅",
    "❌",
    "👀",
    "💯",
    "🚀",
    "🤔",
    "😊",
    "😁",
    "😅",
    "🙌",
    "💪",
    "👌",
    "✋",
    "🤝",
    "💡",
    "⚠️",
    "📌",
    "📎",
    "📝",
    "⏰",
    "☕",
    "🧪",
    "🔬",
    "🐭",
    "🐀",
    "💊",
    "🩺",
    "📊",
    "📅",
    "⭐",
    "✨",
    "🎯",
    "🆗",
    "➕",
    "🙂",
    "😴",
    "🤯",
)
MAX_DISTINCT_REACTIONS = 20

# A channel post's subject line (ChannelMessage.subject).
MAX_SUBJECT_LENGTH = 200
# Latest replies shown under each post in the Posts layout.
POST_PREVIEW_REPLIES = 2
