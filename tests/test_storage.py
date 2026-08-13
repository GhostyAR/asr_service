"""
Unit tests for app.services.storage.validate_upload.

Covers Issues 5 and 6 from docs/overall_issues.md:
- Issue 5: validate_upload crashes with 500 on None content_type
- Issue 6: MIME-only validation rejects valid files from simple HTTP clients
"""
import pytest

from app.services.storage import validate_upload


class TestValidateUpload:
    """Tests for validate_upload() covering MIME type and extension validation."""

    # --- Issue 5: None content_type should not crash ---

    def test_none_content_type_with_valid_extension_must_not_crash(self):
        """
        Issue 5: When a client (e.g. curl) doesn't send a content_type,
        validate_upload must not raise AttributeError on None.startswith().
        It should accept the file based on extension alone.
        """
        # This used to raise AttributeError: 'NoneType' object has no attribute 'startswith'
        result = validate_upload("test.wav", None)
        assert result is True

    def test_none_content_type_with_invalid_extension_rejected(self):
        """Even with None content_type, invalid extension should be rejected."""
        result = validate_upload("document.txt", None)
        assert result is False

    # --- Issue 6: extension-only fallback for generic MIME types ---

    def test_octet_stream_with_valid_extension_accepted(self):
        """
        Issue 6: Clients like curl sending application/octet-stream should be
        accepted when the file extension is a valid audio format.
        """
        result = validate_upload("test.wav", "application/octet-stream")
        assert result is True

    def test_octet_stream_with_invalid_extension_rejected(self):
        """application/octet-stream with invalid extension should be rejected."""
        result = validate_upload("document.txt", "application/octet-stream")
        assert result is False

    # --- Existing behavior that must be preserved ---

    def test_valid_audio_mime_and_extension_accepted(self):
        """Standard case: audio MIME + valid extension should be accepted."""
        result = validate_upload("test.mp3", "audio/mpeg")
        assert result is True

    def test_valid_audio_mime_and_wav_extension_accepted(self):
        """Standard case: audio MIME + valid extension should be accepted."""
        result = validate_upload("test.wav", "audio/wav")
        assert result is True

    def test_invalid_audio_mime_with_valid_extension_rejected(self):
        """A specific non-audio MIME type (text/plain) with valid extension
        should still be rejected — a .mp3 claimed as text/plain is suspicious."""
        result = validate_upload("test.mp3", "text/plain")
        assert result is False

    def test_text_mime_with_invalid_extension_rejected(self):
        """Non-audio MIME + invalid extension should be rejected."""
        result = validate_upload("document.txt", "text/plain")
        assert result is False

    def test_valid_audio_mime_with_invalid_extension_rejected(self):
        """Audio MIME + invalid extension should be rejected."""
        result = validate_upload("fakeaudio.txt", "audio/mpeg")
        assert result is False

    # --- Case-insensitivity of extensions ---

    def test_uppercase_extension_accepted(self):
        """File extensions should be matched case-insensitively."""
        result = validate_upload("TEST.WAV", "audio/wav")
        assert result is True

    def test_uppercase_extension_with_none_content_type_accepted(self):
        """Uppercase extension with None content_type should be accepted."""
        result = validate_upload("TEST.MP3", None)
        assert result is True

    def test_mixed_case_extension_accepted(self):
        """Mixed-case extensions should be accepted."""
        result = validate_upload("test.Mp3", "audio/mpeg")
        assert result is True

    # --- All allowed extensions ---

    @pytest.mark.parametrize("ext", [".mp3", ".wav", ".m4a", ".ogg", ".flac"])
    def test_all_allowed_extensions_accepted_with_none_content_type(self, ext):
        """All allowed audio extensions should be accepted with None content_type."""
        result = validate_upload(f"test{ext}", None)
        assert result is True

    @pytest.mark.parametrize("ext", [".mp3", ".wav", ".m4a", ".ogg", ".flac"])
    def test_all_allowed_extensions_accepted_with_audio_mime(self, ext):
        """All allowed audio extensions should be accepted with audio MIME."""
        result = validate_upload(f"test{ext}", "audio/whatever")
        assert result is True

    @pytest.mark.parametrize("ext", [".mp3", ".wav", ".m4a", ".ogg", ".flac"])
    def test_all_allowed_extensions_accepted_with_octet_stream(self, ext):
        """All allowed audio extensions should be accepted with octet-stream."""
        result = validate_upload(f"test{ext}", "application/octet-stream")
        assert result is True
