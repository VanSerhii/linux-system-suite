Ядро Linux System Suite (шаги 1-4)
Запуск тестов:  sudo apt install python3-pytest python3-pil ;  pytest -q
disk_logic.py   - диски: разделы, клон, формат, бэкапы, восстановление, дубликаты, JPEG
sys_logic.py    - SMART, ядра, репозитории, остатки программ, процессы
tests/          - 61 тест

Проверка на тестовой машине (loop-образы, реальные диски не трогаются):
  sudo apt install parted gdisk e2fsprogs util-linux ntfs-3g
  python3 stand_check.py --dry-run      # только показать команды
  sudo python3 stand_check.py           # выполнить; отчёт в stand_report.txt
