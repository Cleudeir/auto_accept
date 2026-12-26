import os
import json
import logging
from utils import get_config_load_path, get_config_save_path

# Keywords that certify the centred dialog is really the match-found screen.
DEFAULT_OCR_MATCH_KEYWORDS = [
    "partida encontrada",
    "sua partida esta pronta",
    "partida esta pronta",
    "pronto para lutar",
    "aceitar partida",
    "your game is ready",
    "game is ready",
    "ready to battle",
    "accept match",
]

# Keywords that identify a different centred dialog (friend request, party
# invite, coach invite...).  If any of these show up, the match is rejected
# even though the button also says "Aceitar" / "Accept".
DEFAULT_OCR_REJECT_KEYWORDS = [
    "pedido de amizade",
    "pedido de amigo",
    "novo amigo",
    "adicionar amigo",
    "convite de grupo",
    "convidando voce",
    "convite de partida",
    "friend request",
    "new friend",
    "party invite",
    "invited you",
    "coach",
]

class ConfigModel:
    """Model for handling application configuration"""
    
    def __init__(self, config_file="config.json"):
        self.config_file = config_file
        self.logger = logging.getLogger("Dota2AutoAccept.ConfigModel")
        self._config = self._load_default_config()
        self.load()
    
    def _load_default_config(self):
        """Load default configuration values"""
        return {
            "alert_volume": 1.0,
            "selected_device_id": None,
            "always_on_top": False,
            "enhanced_window_focus": True,
            "auto_focus_on_detection": True,
            "brief_focus_then_restore": True,
            "focus_retry_attempts": 3,
            "focus_delay_ms": 150,  # Slightly longer delay for better reliability
            "ui_theme": "dark",  # UI theme: "dark", "light", "system"
            "use_modern_ui": True,  # Use modern CustomTkinter UI
            "detection_threshold": 0.7,  # Detection threshold for image matching
            "auto_detect_dota_monitor": False,  # Auto-detect monitor with Dota 2
            "telegram_enabled": False,
            "telegram_bot_token": "",
            "telegram_chat_id": "",
            "telegram_message": "⚠️ Partida encontrada no Dota 2! Aceitando automaticamente.",
            "telegram_send_screenshots": True,
            "telegram_screenshot_interval": 60,
            "telegram_notify_events": True,
            # OCR validation of the match-found dialog
            "ocr_validation_enabled": True,
            "ocr_required": False,
            "ocr_tesseract_cmd": "",
            "ocr_match_keywords": list(DEFAULT_OCR_MATCH_KEYWORDS),
            "ocr_reject_keywords": list(DEFAULT_OCR_REJECT_KEYWORDS),
        }
    
    def load(self):
        """Load configuration from file"""
        try:
            config_path = get_config_load_path(self.config_file)
            if os.path.exists(config_path):
                with open(config_path, "r") as f:
                    data = json.load(f)
                    # Update config with loaded values, keeping defaults for missing keys
                    for key, value in data.items():
                        if key in self._config:
                            # Validate monitor setting
                            if key == "selected_monitor_capture_setting":
                                if isinstance(value, int) and value > 0:
                                    self._config[key] = value
                                else:
                                    self.logger.warning(
                                        f"Invalid monitor setting '{value}' in config. Using default."
                                    )
                            else:
                                self._config[key] = value
                self.logger.info(f"Configuration loaded successfully from {config_path}")
            else:
                self.logger.info(f"Config file {config_path} not found. Using defaults.")
        except Exception as e:
            self.logger.error(f"Error loading config: {e}. Using defaults.")
    
    def save(self):
        """Save configuration to file"""
        try:
            save_path = get_config_save_path(self.config_file)
            with open(save_path, "w") as f:
                json.dump(self._config, f, indent=2)
            self.logger.info(f"Configuration saved successfully to {save_path}")
        except Exception as e:
            self.logger.error(f"Error saving config: {e}")
    
    def get(self, key, default=None):
        """Get configuration value"""
        return self._config.get(key, default)
    
    def set(self, key, value):
        """Set configuration value and save"""
        if key in self._config:
            self._config[key] = value
            self.save()
            self.logger.info(f"Config updated: {key} = {value}")
        else:
            self.logger.warning(f"Unknown config key: {key}")
    
    def get_all(self):
        """Get all configuration as dictionary"""
        return self._config.copy()
    
    @property
    def alert_volume(self):
        return self._config["alert_volume"]
    
    @alert_volume.setter
    def alert_volume(self, value):
        self.set("alert_volume", float(value))
    
    @property
    def selected_device_id(self):
        return self._config["selected_device_id"]
    
    @selected_device_id.setter
    def selected_device_id(self, value):
        self.set("selected_device_id", value)
    
    
    @property
    def always_on_top(self):
        return self._config["always_on_top"]
    
    @always_on_top.setter
    def always_on_top(self, value):
        self.set("always_on_top", bool(value))

    @property
    def enhanced_window_focus(self):
        return self._config.get("enhanced_window_focus", True)
    
    @enhanced_window_focus.setter
    def enhanced_window_focus(self, value):
        self.set("enhanced_window_focus", bool(value))

    @property
    def auto_focus_on_detection(self):
        return self._config.get("auto_focus_on_detection", True)
    
    @auto_focus_on_detection.setter
    def auto_focus_on_detection(self, value):
        self.set("auto_focus_on_detection", bool(value))

    @property
    def brief_focus_then_restore(self):
        return self._config.get("brief_focus_then_restore", True)

    @brief_focus_then_restore.setter
    def brief_focus_then_restore(self, value):
        self.set("brief_focus_then_restore", bool(value))

    @property
    def focus_retry_attempts(self):
        return self._config.get("focus_retry_attempts", 3)
    
    @focus_retry_attempts.setter
    def focus_retry_attempts(self, value):
        self.set("focus_retry_attempts", int(value))

    @property
    def focus_delay_ms(self):
        return self._config.get("focus_delay_ms", 100)
    
    @focus_delay_ms.setter
    def focus_delay_ms(self, value):
        self.set("focus_delay_ms", int(value))

    @property
    def ui_theme(self):
        return self._config.get("ui_theme", "dark")
    
    @ui_theme.setter
    def ui_theme(self, value):
        self.set("ui_theme", str(value))

    @property
    def use_modern_ui(self):
        return self._config.get("use_modern_ui", True)
    
    @use_modern_ui.setter
    def use_modern_ui(self, value):
        self.set("use_modern_ui", bool(value))

    @property
    def detection_threshold(self):
        return self._config.get("detection_threshold", 0.7)
    
    @detection_threshold.setter
    def detection_threshold(self, value):
        self.set("detection_threshold", float(value))

    @property
    def telegram_enabled(self):
        return self._config.get("telegram_enabled", False)
    
    @telegram_enabled.setter
    def telegram_enabled(self, value):
        self.set("telegram_enabled", bool(value))

    @property
    def telegram_bot_token(self):
        return self._config.get("telegram_bot_token", "")
    
    @telegram_bot_token.setter
    def telegram_bot_token(self, value):
        self.set("telegram_bot_token", str(value))

    @property
    def telegram_chat_id(self):
        return self._config.get("telegram_chat_id", "")
    
    @telegram_chat_id.setter
    def telegram_chat_id(self, value):
        self.set("telegram_chat_id", str(value))

    @property
    def telegram_message(self):
        return self._config.get("telegram_message", "")
    
    @telegram_message.setter
    def telegram_message(self, value):
        self.set("telegram_message", str(value))

    @property
    def telegram_send_screenshots(self):
        return self._config.get("telegram_send_screenshots", True)
    
    @telegram_send_screenshots.setter
    def telegram_send_screenshots(self, value):
        self.set("telegram_send_screenshots", bool(value))

    @property
    def telegram_screenshot_interval(self):
        return self._config.get("telegram_screenshot_interval", 60)
    
    @telegram_screenshot_interval.setter
    def telegram_screenshot_interval(self, value):
        self.set("telegram_screenshot_interval", int(value))

    @property
    def telegram_notify_events(self):
        return self._config.get("telegram_notify_events", True)
    
    @telegram_notify_events.setter
    def telegram_notify_events(self, value):
        self.set("telegram_notify_events", bool(value))

    @property
    def auto_detect_dota_monitor(self):
        return self._config.get("auto_detect_dota_monitor", False)
    
    @auto_detect_dota_monitor.setter
    def auto_detect_dota_monitor(self, value):
        self.set("auto_detect_dota_monitor", bool(value))

    @property
    def ocr_validation_enabled(self):
        return self._config.get("ocr_validation_enabled", True)

    @ocr_validation_enabled.setter
    def ocr_validation_enabled(self, value):
        self.set("ocr_validation_enabled", bool(value))

    @property
    def ocr_required(self):
        """When True a missing/unreadable OCR never accepts the match."""
        return self._config.get("ocr_required", False)

    @ocr_required.setter
    def ocr_required(self, value):
        self.set("ocr_required", bool(value))

    @property
    def ocr_tesseract_cmd(self):
        return self._config.get("ocr_tesseract_cmd", "")

    @ocr_tesseract_cmd.setter
    def ocr_tesseract_cmd(self, value):
        self.set("ocr_tesseract_cmd", str(value).strip())

    @property
    def ocr_match_keywords(self):
        return self._config.get(
            "ocr_match_keywords", list(DEFAULT_OCR_MATCH_KEYWORDS)
        )

    @ocr_match_keywords.setter
    def ocr_match_keywords(self, value):
        if isinstance(value, list):
            self.set("ocr_match_keywords", [str(v) for v in value])

    @property
    def ocr_reject_keywords(self):
        return self._config.get(
            "ocr_reject_keywords", list(DEFAULT_OCR_REJECT_KEYWORDS)
        )

    @ocr_reject_keywords.setter
    def ocr_reject_keywords(self, value):
        if isinstance(value, list):
            self.set("ocr_reject_keywords", [str(v) for v in value])
