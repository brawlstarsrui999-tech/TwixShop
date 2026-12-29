"""Single Wispbyte entry point."""
import os
import sys
from settings import ROOT, load_settings

def start():
    os.umask(0o077)
    os.chdir(ROOT)
    load_settings()
    from setup_tls import prepare
    prepare()
    from bot import run
    run()

if __name__ == "__main__":
    try:
        start()
    except (OSError, ValueError) as error:
        sys.exit("Ошибка запуска: проверьте .env и пару data/tls/server.crt + server.key. "
                 "Файлы не заменены. Тип ошибки: "+type(error).__name__)
