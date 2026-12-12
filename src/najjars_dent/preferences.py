"""Read legacy INI values defensively and check each preference save."""

from pathlib import Path

from PySide6.QtCore import QSettings

from .models import DEFAULT_VAT_RATE

DEFAULT_SCALE = 100
MIN_SCALE = 50
MAX_SCALE = 200


class Preferences:
    def __init__(self, settings: QSettings | None = None):
        self.settings = (
            settings
            if settings is not None
            else QSettings(
                QSettings.Format.IniFormat,
                QSettings.Scope.UserScope,
                "Najjar Dent",
                "Preferences",
            )
        )

    def _integer(self, key: str, default: int) -> int:
        # INI values may be strings after a restart. Avoid Qt's silent conversion
        # of malformed values to zero, or Python's conversion of True to 1.
        value = self.settings.value(key)
        if type(value) is int:
            return value
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                pass
        return default

    def _save(self, values: dict[str, int | str | bool]) -> None:
        previous = {key: self.settings.value(key) for key in values}
        if self.settings.status() != QSettings.Status.NoError:
            raise OSError("Check the settings file and restart the app.")
        try:
            for key, value in values.items():
                self.settings.setValue(key, value)
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                raise OSError(
                    "Check available disk space and write permissions, then restart the app."
                )
        except OSError:
            # QSettings retains failed writes in memory. Keep the last saved VAT
            # and other preferences active even after a failed sync.
            for key, value in previous.items():
                if value is None:
                    self.settings.remove(key)
                else:
                    self.settings.setValue(key, value)
            raise

    @property
    def secondary_backup(self) -> Path | None:
        value = self.settings.value("backups/secondary")
        if isinstance(value, str) and value:
            path = Path(value)
            if path.is_absolute() and path.name.startswith("Najjar Dent backups-"):
                return path
        return None

    def set_secondary_backup(self, path: Path | None) -> None:
        self._save({"backups/secondary": str(path) if path else ""})

    @property
    def theme(self) -> str:
        return "dark" if self.settings.value("theme") == "dark" else "light"

    def set_theme(self, theme: str) -> None:
        self._save({"theme": theme})

    @property
    def vat_rate(self) -> int:
        rate = self._integer("vat/rate", DEFAULT_VAT_RATE)
        return rate if 1 <= rate <= 10_000 else DEFAULT_VAT_RATE

    def set_vat(self, rate: int) -> None:
        self._save({"vat/rate": self._valid_rate(rate)})

    @staticmethod
    def _valid_rate(rate: int) -> int:
        if type(rate) is not int or not 1 <= rate <= 10_000:
            raise ValueError("VAT must be between 0.01% and 100%.")
        return rate

    @property
    def screen_scale(self) -> int:
        return self._scale("worksheet/screen_scale")

    @property
    def print_scale(self) -> int:
        return self._scale("worksheet/print_scale")

    def _scale(self, key: str) -> int:
        scale = self._integer(key, DEFAULT_SCALE)
        return max(MIN_SCALE, min(MAX_SCALE, scale))

    @property
    def print_language(self) -> str:
        language = self.settings.value("worksheet/print_language")
        return language if language in ("english", "hebrew", "both") else "both"

    @property
    def black_and_white(self) -> bool:
        value = self.settings.value("worksheet/black_and_white")
        return str(value).strip().lower() in ("true", "1")

    def set_worksheet(
        self,
        screen_scale: int,
        print_scale: int,
        print_language: str,
        black_and_white: bool,
        *,
        vat_rate: int | None = None,
    ) -> None:
        values = {
            "worksheet/screen_scale": screen_scale,
            "worksheet/print_scale": print_scale,
            "worksheet/print_language": print_language,
            "worksheet/black_and_white": black_and_white,
        }
        if vat_rate is not None:
            values["vat/rate"] = self._valid_rate(vat_rate)
        self._save(values)
