"""Ustawienia wspólne dla aplikacji i serwera aktualizacji."""

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent

VERSION = "1.1.1"
UPDATE_IP = "http://192.168.100.147"
PORT = 5000
PASSWORD = "1111"
IP = "192.168.100.224"

OSCAM_CONF_PATH = "/etc/tuxbox/config/oscam.server"
RESTART_SOFTCAM_COMMAND = "/etc/init.d/softcam restart"
TEMP_MAIL_URL = "https://temp-mail.org/en/"
TARGET_SITE_URL = "https://cccam.eu/"