"""Переклад інтерфейсу. Тексти в коді — українською; EN — англійський переклад.

_("текст {a0}", a0=…) повертає переклад для поточної мови й підставляє значення.
N_("текст") лише позначає рядок для перекладу (для констант модуля; перекладається
вже під час використання через _(константа))."""
import os

LANGUAGES = {"en": "English", "uk": "Українська"}
_lang = "en"


def detect_language(preferred=None):
    """'uk' або 'en': явний вибір, інакше мова системи (українська → uk, решта → en)."""
    if preferred in LANGUAGES:
        return preferred
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var, "")
        if value:
            return "uk" if value.lower().startswith("uk") else "en"
    return "en"


def set_language(lang):
    global _lang
    _lang = lang if lang in LANGUAGES else "en"


def language():
    return _lang


def N_(text):
    return text


def _(text, **values):
    if _lang == "en":
        text = EN.get(text, text)
    return text.format(**values) if values else text


EN = {
    'Вт':
        'W',
    '{a0:.0f} МБ':
        '{a0:.0f} MB',
    '{a0:.1f} ГБ':
        '{a0:.1f} GB',
    ' · {a0} ГБ':
        ' · {a0} GB',
    '{a0} хв':
        '{a0} min',
    '{a0:.0f} об/хв':
        '{a0:.0f} RPM',
    'немає даних':
        'no data',
    'код завершення {a0}':
        'exit code {a0}',
    'невідома помилка':
        'unknown error',
    'Помилка: ':
        'Error: ',
    'Готово':
        'Done',
    'Скасовано':
        'Cancelled',
    'Мова інтерфейсу. Після вибору програма перезапуститься.':
        'Interface language. The app restarts after you choose one.',
    'Потрібні права адміністратора — з’явиться системний діалог автентифікації.':
        'Administrator rights are required — a system authentication dialog will appear.',
    'Очікуємо підтвердження в діалозі KDE…':
        'Waiting for confirmation in the KDE dialog…',
    'Дію скасовано: права адміністратора не надано.':
        'Action cancelled: administrator rights were not granted.',
    'Спершу завершіть попередню дію в діалозі KDE.':
        'Finish the previous action in the KDE dialog first.',
    'Не знайдено pkexec (пакет polkit).':
        'pkexec not found (polkit package).',
    'Не вдалося запустити pkexec: {a0}':
        'Failed to start pkexec: {a0}',
    'Не знайдено системну програму для цієї дії.':
        'The system program for this action was not found.',
    'Не знайдено системний python3, якому можна довірити запуск із правами root.':
        'No system python3 that can be trusted to run as root was found.',
    'активна':
        'active',
    'у режимі сну':
        'suspended',
    'переходить у сон':
        'suspending',
    'виходить зі сну':
        'resuming',
    'увімкнення й вимкнення моніторів':
        'turning monitors on and off',
    'назви відеокарт':
        'graphics card names',
    'метрики й процеси NVIDIA (пропрієтарний драйвер)':
        'NVIDIA metrics and processes (proprietary driver)',
    'метрики Intel':
        'Intel metrics',
    'GPU Tinker — відсутні інструменти':
        'GPU Tinker — missing tools',
    'Деякі системні інструменти не встановлено, тому частина функцій (керування моніторами, метрики GPU, процеси у відеопам’яті) працюватиме обмежено. Позначте, що встановити:':
        'Some system tools are not installed, so some features (monitor control, GPU metrics, processes in video memory) will be limited. Select what to install:',
    'Пакет: {a0}':
        'Package: {a0}',
    'Встановити':
        'Install',
    'Пропустити':
        'Skip',
    'Не вдалося встановити':
        'Installation failed',
    'Не знайдено жодного підтримуваного пакетного менеджера (dnf, yum, apt, zypper).':
        'No supported package manager found (dnf, yum, apt, zypper).',
    'Встановлення скасовано.':
        'Installation cancelled.',
    '{a0} завершився з помилкою:\n\n{a1}':
        '{a0} failed:\n\n{a1}',
    'Встановлено: ':
        'Installed: ',
    'kscreen-doctor не встановлено — керування моніторами недоступне (пакет kscreen).':
        'kscreen-doctor is not installed — monitor control is unavailable (kscreen package).',
    'Звільнення карти для обчислень':
        'Free a card for compute',
    '&Карта:':
        '&Card:',
    'Відеокарта, яку треба звільнити від робочого столу, щоб уся її пам’ять була доступна для обчислень.':
        'The graphics card to free from the desktop so all of its memory is available for compute.',
    'Вимкнути монітори цієї карти':
        'Turn off this card’s monitors',
    'Діє одразу, виходити із сесії не потрібно.':
        'Takes effect immediately, no need to log out.',
    'Перенести робочий стіл (KWin) на іншу карту':
        'Move the desktop (KWin) to another card',
    'Набуде чинності після повторного входу в сесію.':
        'Takes effect after you log in again.',
    'Скинути все':
        'Reset all',
    'Увімкнути всі монітори й видалити налаштування GPU Tinker для наступного входу.':
        'Turn on all monitors and remove the GPU Tinker setting for the next login.',
    'Увімкнути всі монітори й видалити налаштування GPU Tinker для наступного входу?':
        'Turn on all monitors and remove the GPU Tinker setting for the next login?',
    'Застосувати':
        'Apply',
    'Кнопка активна, коли вибране відрізняється від поточного стану.':
        'Enabled when your selection differs from the current state.',
    'карті {a0}':
        '{a0}',
    'карті, яку система обрала за замовчуванням':
        'the card the system chose by default',
    'карті, яку обере система':
        'the card the system chooses',
    'Зараз робочий стіл працює на {a0}.':
        'The desktop currently runs on {a0}.',
    'Після наступного входу робочий стіл і далі працюватиме на {a0}.':
        'After the next login the desktop will keep running on {a0}.',
    'Після наступного входу робочий стіл працюватиме на {a0}.':
        'After the next login the desktop will run on {a0}.',
    'Після «Застосувати» й повторного входу робочий стіл працюватиме на {a0}.':
        'After “Apply” and logging in again, the desktop will run on {a0}.',
    'Після «Застосувати» монітори карти {a0} буде одразу вимкнено.':
        'After “Apply”, the monitors of {a0} will be turned off immediately.',
    'Після «Застосувати» монітори карти {a0} буде одразу ввімкнено.':
        'After “Apply”, the monitors of {a0} will be turned on immediately.',
    'Файл {a0} створено не GPU Tinker, тому програма його не змінюватиме.':
        'The file {a0} was not created by GPU Tinker, so the app will not change it.',
    'До цієї карти не підключено моніторів.':
        'No monitors are connected to this card.',
    'Неможливо перенести робочий стіл':
        'Cannot move the desktop',
    'Файл {a0} уже існує, але створений не GPU Tinker, тому його не змінено.\n\nПерейменуйте або видаліть його, якщо хочете, щоб цим налаштуванням керувала GPU Tinker.':
        'The file {a0} already exists but was not created by GPU Tinker, so it was left unchanged.\n\nRename or delete it if you want GPU Tinker to manage this setting.',
    'До інших карт не підключено жодного ввімкненого монітора, тож робочому столу нема де працювати.':
        'No enabled monitor is connected to the other cards, so the desktop would have nowhere to run.',
    'Не вдалося зберегти налаштування':
        'Failed to save the setting',
    'Не вдалося видалити налаштування':
        'Failed to remove the setting',
    'Не вдалося видалити налаштування: {a0}':
        'Failed to remove the setting: {a0}',
    'Стан моніторів не змінено: {a0}':
        'Monitor state was not changed: {a0}',
    'Налаштування для наступного входу збережено.':
        'The setting for the next login was saved.',
    'Налаштування для наступного входу видалено.':
        'The setting for the next login was removed.',
    'Сторонній файл налаштувань залишено без змін.':
        'The third-party settings file was left unchanged.',
    'Усе скинуто до стандартного стану.':
        'Everything has been reset to the default state.',
    'Потрібен повторний вхід':
        'Log in again',
    '{a0} потрібно вийти із сесії та ввійти знову.\n\nПеред виходом збережіть роботу у відкритих програмах.':
        '{a0} you need to log out and log back in.\n\nSave your work in open applications before logging out.',
    'Щоб перенести робочий стіл на іншу карту,':
        'To move the desktop to another card,',
    'Щоб повернути робочий стіл на основну карту,':
        'To return the desktop to the main card,',
    'Вийти зараз':
        'Log out now',
    'Пізніше':
        'Later',
    '{a0} · драйвер {a1} · PCI {a2}':
        '{a0} · driver {a1} · PCI {a2}',
    'Для обчислень':
        'For compute',
    'Цю карту обрано в панелі «Звільнення карти».':
        'This card is selected in the “Free a card” panel.',
    'Відеопам’ять':
        'Video memory',
    'Навантаження':
        'Load',
    'спільна з оперативною пам’яттю':
        'shared with system RAM',
    'Останні {a0} хв: навантаження (колір виділення) і заповненість відеопам’яті (сіра лінія).':
        'Last {a0} min: load (accent color) and video memory usage (grey line).',
    'Температура {a0:.0f} °C':
        'Temperature {a0:.0f} °C',
    'споживання {a0:.0f} Вт':
        'power {a0:.0f} W',
    'стан: {a0}':
        'state: {a0}',
    'Температура й споживання недоступні.':
        'Temperature and power are unavailable.',
    'Помилка збору даних: {a0}':
        'Data collection error: {a0}',
    'Монітори':
        'Monitors',
    'Монітори не підключено.':
        'No monitors connected.',
    'Увімкнено':
        'On',
    'Вимкнено':
        'Off',
    'Увімкнути':
        'Turn on',
    'Вимкнути':
        'Turn off',
    'Увімкнути всі':
        'Turn all on',
    'Вимкнути всі':
        'Turn all off',
    'Увімкнено: {a0}.':
        'Turned on: {a0}.',
    'Вимкнено: {a0}.':
        'Turned off: {a0}.',
    'Неможливо вимкнути':
        'Cannot turn off',
    'Це вимкнуло б усі монітори. Залиште ввімкненим хоча б один.':
        'This would turn off all monitors. Keep at least one on.',
    'Останній активний монітор вимкнути не можна.':
        'The last active monitor cannot be turned off.',
    'Вентилятор':
        'Fan',
    '{a0} (авто)':
        '{a0} (auto)',
    '{a0} (ціль {a1:.0f} об/хв)':
        '{a0} (target {a1:.0f} RPM)',
    '{a0} (ручний, захист увімкнено)':
        '{a0} (manual, protection on)',
    '{a0} (ручний, БЕЗ ЗАХИСТУ)':
        '{a0} (manual, NO PROTECTION)',
    'Автоматичний режим повернеться сам, якщо карта перегріється або GPU Tinker завершиться.':
        'Automatic mode will return by itself if the card overheats or GPU Tinker exits.',
    'Ручний режим задано не цією програмою або її захист не працює: за перегріву вентилятор не прискориться сам. Натисніть «Авто» або «Задати».':
        'Manual mode was set by another program or its protection is not running: the fan will not speed up on its own if the card overheats. Click “Auto” or “Set”.',
    'Задати':
        'Set',
    'Авто':
        'Auto',
    'Перевести вентилятор у ручний режим і встановити вибрану швидкість (PWM).\nЗахист: автоматичний режим повернеться сам, якщо карта перегріється або GPU Tinker завершиться.':
        'Switch the fan to manual mode and set the selected speed (PWM).\nProtection: automatic mode returns by itself if the card overheats or GPU Tinker exits.',
    'Повернути автоматичне керування вентилятором.':
        'Return to automatic fan control.',
    'Швидкість вентилятора (PWM), 20–100 %.':
        'Fan speed (PWM), 20–100 %.',
    'Ручне керування недоступне.':
        'Manual control is unavailable.',
    'Не знайдено pwm1 або pwm1_enable для керування вентилятором.':
        'pwm1 or pwm1_enable for fan control was not found.',
    'Не вдалося визначити максимальне значення PWM вентилятора.':
        'Could not determine the maximum fan PWM value.',
    'Не знайдено датчиків температури карти — без них захист вентилятора неможливий, тому ручний режим не ввімкнено.':
        'No card temperature sensors were found — fan protection is impossible without them, so manual mode was not enabled.',
    'Швидкість вентилятора: {a0} % (PWM {a1}/{a2}). Захист поверне авторежим за перегріву (від {a3} °C) або після завершення GPU Tinker.':
        'Fan speed: {a0} % (PWM {a1}/{a2}). Protection will restore auto mode on overheating (from {a3} °C) or when GPU Tinker exits.',
    'Не вдалося встановити швидкість вентилятора: {a0}':
        'Failed to set the fan speed: {a0}',
    'Не знайдено pwm1_enable, щоб повернути автоматичний режим.':
        'pwm1_enable was not found, so automatic mode cannot be restored.',
    'Увімкнено автоматичне керування вентилятором.':
        'Automatic fan control enabled.',
    'Не вдалося повернути автоматичний режим вентилятора: {a0}':
        'Failed to restore automatic fan mode: {a0}',
    'Драйвер не ввімкнув ручний режим вентилятора':
        'The driver did not enable manual fan mode',
    'Не вдалося відновити попередній режим вентилятора':
        'Failed to restore the previous fan mode',
    'Драйвер не повернув автоматичний режим вентилятора':
        'The driver did not restore automatic fan mode',
    'Ліміт потужності':
        'Power limit',
    'зараз {a0:.0f} Вт (допустимо {a1:.0f}–{a2:.0f} Вт)':
        'now {a0:.0f} W (allowed {a1:.0f}–{a2:.0f} W)',
    'Встановити вибраний ліміт потужності (nvidia-smi).\nЛіміт діє до перезавантаження комп’ютера.':
        'Set the selected power limit (nvidia-smi).\nThe limit lasts until the computer restarts.',
    'Не знайдено системний nvidia-smi або індекс GPU.':
        'System nvidia-smi or the GPU index was not found.',
    'Встановлено ліміт потужності {a0} Вт. Він діятиме до перезавантаження комп’ютера.':
        'Power limit set to {a0} W. It lasts until the computer restarts.',
    'Не вдалося встановити ліміт потужності ({a0}).':
        'Failed to set the power limit ({a0}).',
    'Метрики Intel':
        'Intel metrics',
    'ще не отримано':
        'not received yet',
    'Оновити':
        'Refresh',
    'Прочитати метрики через intel_gpu_top. За потреби програма разово надасть йому дозвіл CAP_PERFMON, після чого метрики оновлюватимуться автоматично.':
        'Read metrics with intel_gpu_top. If needed, the app grants it the CAP_PERFMON permission once, after which metrics refresh automatically.',
    'intel_gpu_top не встановлено, тому метрики Intel недоступні. Встановіть пакет intel-gpu-tools.':
        'intel_gpu_top is not installed, so Intel metrics are unavailable. Install the intel-gpu-tools package.',
    'Читаємо метрики {a0} (intel_gpu_top)…':
        'Reading {a0} metrics (intel_gpu_top)…',
    'intel_gpu_top розташовано поза системними каталогами, тому запускати його з правами root небезпечно.':
        'intel_gpu_top is located outside system directories, so running it as root is unsafe.',
    'intel_gpu_top не повернув даних ({a0}).':
        'intel_gpu_top returned no data ({a0}).',
    'Дозвіл CAP_PERFMON надано — надалі метрики читатимуться без прав root.':
        'CAP_PERFMON granted — metrics will now be read without root.',
    'Метрики {a0}: {a1}':
        '{a0} metrics: {a1}',
    'intel_gpu_top не повернув жодної метрики.':
        'intel_gpu_top returned no metrics.',
    'навантаження {a0:.0f} %':
        'load {a0:.0f} %',
    'частота {a0:.0f} МГц':
        'frequency {a0:.0f} MHz',
    'споживання {a0:.1f} Вт':
        'power {a0:.1f} W',
    'пам’ять: читання {a0:.0f}, запис {a1:.0f} {a2}':
        'memory: read {a0:.0f}, write {a1:.0f} {a2}',
    'Метрики Intel не читаються без прав root — натисніть «Оновити» в картці Intel (діалог KDE разово надасть дозвіл CAP_PERFMON).':
        'Intel metrics cannot be read without root — click “Refresh” on the Intel card (the KDE dialog grants CAP_PERFMON once).',
    'Процеси на відеокартах':
        'Processes on graphics cards',
    'NVIDIA показує всі процеси; для AMD та Intel без прав адміністратора видно лише ваші.':
        'NVIDIA shows all processes; for AMD and Intel only yours are visible without administrator rights.',
    'Показувати процеси лише вибраної карти.':
        'Show processes of the selected card only.',
    'Усі карти':
        'All cards',
    'Назва або PID':
        'Name or PID',
    'Карта':
        'Card',
    'Процес':
        'Process',
    'Обсяг відеопам’яті, який займає процес.':
        'Video memory used by the process.',
    'AMD/Intel — за часом роботи рушіїв GPU з fdinfo; NVIDIA — SM utilization з nvidia-smi pmon.\nЯкщо карта NVIDIA не навантажена, для її процесів показано 0 %.\n«—» означає, що драйвер не надає окремого показника для процесу або ще не зібрано двох вимірів.':
        'AMD/Intel — from GPU engine time in fdinfo; NVIDIA — SM utilization from nvidia-smi pmon.\nIf an NVIDIA card is idle, its processes show 0 %.\n“—” means the driver provides no per-process value or two samples have not been collected yet.',
    'Показати всі процеси':
        'Show all processes',
    'Оновити повний список':
        'Refresh full list',
    'Прочитати процеси всіх користувачів. Результат актуальний {a0} хв.':
        'Read the processes of all users. The result stays current for {a0} min.',
    'Отримано повний список процесів; він актуальний {a0} хв.':
        'Full process list received; it stays current for {a0} min.',
    'Сканування з правами root не виконано ({a0}).':
        'Root scan failed ({a0}).',
    'Не вдалося прочитати результат сканування з правами root.':
        'Failed to read the root scan result.',
    'Помилка читання процесів: {a0}':
        'Error reading processes: {a0}',
    'інші процеси (видно лише з правами root)':
        'other processes (visible only with root)',
    'без процесу (ядро, драйвер)':
        'no process (kernel, driver)',
    'Не вдалося запустити nvidia-smi pmon: {a0}':
        'Failed to start nvidia-smi pmon: {a0}',
    'Не вдалося прочитати завантаження процесів NVIDIA: {a0}':
        'Failed to read NVIDIA process load: {a0}',
    'Завершити процес':
        'End process',
    'Попросити вибраний процес завершитися (SIGTERM). Якщо він не відповідає, програма запропонує завершити його примусово.':
        'Ask the selected process to exit (SIGTERM). If it does not respond, the app offers to kill it.',
    'Копіювати PID':
        'Copy PID',
    'Вибраний рядок не відповідає процесу, який можна завершити.':
        'The selected row is not a process that can be ended.',
    'Завершити процес {a0} (PID {a1})?\n\nНезбережені дані цієї програми буде втрачено.':
        'End process {a0} (PID {a1})?\n\nUnsaved data in this program will be lost.',
    'Процесу {a0} (PID {a1}) надіслано сигнал завершення.':
        'Sent the exit signal to {a0} (PID {a1}).',
    'Процес {a0} (PID {a1}) уже завершився.':
        'Process {a0} (PID {a1}) has already exited.',
    'Процес не відповідає':
        'Process not responding',
    'Процес {a0} (PID {a1}) досі працює.\n\nЗавершити його примусово? Програма не матиме змоги нічого зберегти.':
        'Process {a0} (PID {a1}) is still running.\n\nKill it? The program will not be able to save anything.',
    'Процес {a0} (PID {a1}) завершено примусово.':
        'Process {a0} (PID {a1}) was killed.',
    'Не вдалося завершити {a0}: {a1}':
        'Failed to end {a0}: {a1}',
    'Недостатньо прав':
        'Insufficient permissions',
    'Процес {a0} (PID {a1}) належить іншому користувачу або системі.\n\nЗавершити його з правами адміністратора?':
        'Process {a0} (PID {a1}) belongs to another user or the system.\n\nEnd it with administrator rights?',
    'Процес {a0} (PID {a1}) завершено з правами root.':
        'Process {a0} (PID {a1}) was ended as root.',
    'Показати вікно':
        'Show window',
    'Згортати в лоток під час закриття':
        'Minimize to tray on close',
    'Вийти':
        'Quit',
    'GPU Tinker працює далі':
        'GPU Tinker keeps running',
    'Програма згорнута в системний лоток. Вийти можна з його меню; там само вимикається згортання під час закриття.':
        'The app was minimized to the system tray. You can quit from its menu, where you can also turn off minimizing on close.',
    'Відкликати права root':
        'Revoke root rights',
    'Завершити сеанс прав адміністратора. Далі кожна дія з правами root знову питатиме пароль.':
        'End the administrator session. After that, every root action will ask for the password again.',
    'Надати права root':
        'Grant root rights',
    'Один раз надати права адміністратора до закриття програми: повний список процесів оновлюватиметься автоматично, а дії з правами root не питатимуть пароль щоразу.':
        'Grant administrator rights once until the app closes: the full process list updates automatically, and root actions stop asking for the password every time.',
    'Помічник root відхилив цю команду.':
        'The root helper rejected this command.',
    'Права root відкликано.':
        'Root rights revoked.',
    'Права root надано до закриття програми.':
        'Root rights granted until the app closes.',
    'Сеанс прав root завершився несподівано.':
        'The root session ended unexpectedly.',
    'Налаштування':
        'Settings',
    'Налаштування програми':
        'Application settings',
    'GPU Tinker — права адміністратора':
        'GPU Tinker — administrator rights',
    'Запитувати права root під час запуску':
        'Ask for root rights at startup',
    'Надати':
        'Grant',
    'Надати GPU Tinker права адміністратора на цей сеанс? Пароль знадобиться один раз, а не для кожної дії окремо. З ними програма:':
        'Grant GPU Tinker administrator rights for this session? You enter the password once instead of for every action. With them, the app:',
    'Не зараз':
        'Not now',
    'Права діють, доки програма відкрита, і лише для цих дій. Надати їх пізніше можна кнопкою «Надати права root» унизу вікна.':
        'The rights last while the app is open and cover only these actions. You can grant them later with the “Grant root rights” button at the bottom of the window.',
    '• показує процеси всіх користувачів у відеопам’яті й оновлює їх автоматично;\n• завершує чужі процеси, керує вентилятором і лімітом потужності без повторного пароля.':
        '• shows all users’ processes in video memory and updates them automatically;\n• ends other users’ processes and controls the fan and power limit without asking for the password again.',
}
