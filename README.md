# CrossLab

ប្រព័ន្ធគ្រប់គ្រងកុំព្យូទ័រ បណ្តាញ និងសុវត្ថិភាព សម្រាប់ Lab ក្រុមហ៊ុន ឬសាលារៀន។

| ផ្នែក  | បច្ចេកវិទ្យា      | តួនាទី                                                                      |
| ----------- | ----------------------------- | --------------------------------------------------------------------------------- |
| `server/` | FastAPI, SQLAlchemy, Alembic  | API, database, ការជូនដំណឹង, bot                                        |
| `web/`    | React, TypeScript, Ant Design | Dashboard (៥ ភាសា)                                     |
| `agent/`  | Python                        | កម្មវិធីលើម៉ាស៊ីននីមួយៗ, Watchdog, tray, browser extension |

មុខងារទាំងអស់ និងស្ថានភាពតេស្ត៖ [CHECKLIST.md](CHECKLIST.md)។

## ១. ចាប់ផ្តើម server

ត្រូវការ Python 3.12 ឡើងទៅ និង Node.js 22 ឡើងទៅ។

```bash
cd server
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd ../web && npm ci && npm run build
cd ../server && .venv/bin/python -m app.cli run
```

លើ Windows សូមប្រើ `.venv\Scripts\python` ជំនួស `.venv/bin/python`។

បើក [http://127.0.0.1:8000](http://127.0.0.1:8000) រួចវាយលេខកូដដែលបង្ហាញក្នុង Terminal ដើម្បីបង្កើតគណនី admin ដំបូង។ បន្ទាប់មក សូមបើក 2FA ក្នុង "គណនីខ្ញុំ"។

- Port 8000 គឺ Dashboard។ វាបើកតែលើម៉ាស៊ីន server ប៉ុណ្ណោះ។ បើប្តូរ `CROSSLAB_ADMIN_HOST` ទៅ IP ផ្សេង HTTPS នឹងបើកដោយស្វ័យប្រវត្តិ។
- Port 8443 គឺសម្រាប់ agent (HTTPS/WSS និង mTLS)។ សូមអនុញ្ញាត port នេះក្នុង firewall របស់ server។
- ការកំណត់ផ្សេងៗ៖ ចម្លង `.env.example` ទៅ `.env`។
- ត្រូវដំណើរការ server តែមួយ process ប៉ុណ្ណោះ។
- ភ្លេចពាក្យសម្ងាត់៖ `python -m app.cli create-admin <ឈ្មោះ>`។

**ត្រូវ backup folder `server/data` ទាំងមូល។** វាមាន key និង CA។ បើបាត់ អ្នកត្រូវចុះឈ្មោះម៉ាស៊ីនទាំងអស់ឡើងវិញ។

## ២. បន្ថែមម៉ាស៊ីន

ចូល **ម៉ាស៊ីន > បន្ថែមម៉ាស៊ីន** បង្កើតលេខកូដ រួចជ្រើសផ្ទាំងតាម OS។ ចម្លងពាក្យបញ្ជាមួយបន្ទាត់ទៅបិទភ្ជាប់លើម៉ាស៊ីននោះ។ បើគ្មាន Python វាដំឡើងឱ្យដោយខ្លួនឯង។

| OS | Client | កំណត់ចំណាំ |
| --- | --- | --- |
| Windows 10 (1803), 11, Server 2019 ឡើងទៅ | Agent ពេញ | Intel/AMD និង ARM |
| macOS 11 ឡើងទៅ | Agent ពេញ | Apple Silicon និង Intel |
| Ubuntu, Debian, Fedora, RHEL/Rocky 9, openSUSE, Arch, Alpine, Raspberry Pi OS | Agent ពេញ | ត្រូវការ Python 3.9 ឡើងទៅ |
| Android, iPhone, iPad, ChromeOS | ទំព័រ web | ស្នើសុំជំនួយ និងទទួលសារប៉ុណ្ណោះ |

ពាក្យបញ្ជានោះផ្ទៀងផ្ទាត់ key ឬ checksum របស់ server មុនដំណើរការជា admin។ បើ server ប្តូរ IP ឬ update សូមបង្កើតលេខកូដថ្មី។

សូមចាប់ផ្តើមដោយធីក **មើលប៉ុណ្ណោះ** (`--no-enforce`) លើម៉ាស៊ីន ២ ឬ ៣ ជាមុន។ របៀបនេះមើលព័ត៌មានតែប៉ុណ្ណោះ វាមិនបិទ ឬប្តូរអ្វីឡើយ។

### ទូរសព្ទ និង Chromebook

ទំព័រនេះបិទពីដំបូង។ ដើម្បីបើក ដាក់ក្នុង `server/.env` រួចបើក server ឡើងវិញ ហើយអនុញ្ញាត port 8444 ក្នុង firewall៖

```text
CROSSLAB_MOBILE_PORT=8444
CROSSLAB_MOBILE_CERT=/path/fullchain.pem
CROSSLAB_MOBILE_KEY=/path/privkey.pem
CROSSLAB_MOBILE_URL=https://it.your-company.com:8444
```

- ត្រូវការ certificate ដែលទូរសព្ទទុកចិត្ត (ដូចជា Let's Encrypt សម្រាប់ឈ្មោះ domain របស់អ្នក)។ បើទុកទទេ browser នឹងព្រមាន។ កុំបង្រៀនបុគ្គលិកឱ្យចុចរំលងការព្រមាននោះ។
- សារបង្ហាញតែពេលទំព័របើក។ មិនមាន push notification ទេ។
- វាមិនអាចចាក់សោ មើលកម្មវិធី ឬបញ្ជាទូរសព្ទបានទេ។ ការងារនោះត្រូវការ MDM ដូចជា Android Enterprise ឬ Apple MDM។

**មុនដំឡើងដោយមិនដាក់ `--no-enforce` សូមពិនិត្យការកំណត់ពីរនេះ ដែលបើកពីដំបូង៖**

- បញ្ជី USB អនុញ្ញាត៖ USB storage ទាំងអស់ដែលមិនទាន់ចុះបញ្ជីនឹងត្រូវបិទ។
- ផ្តាច់បណ្តាញស្វ័យប្រវត្តិ៖ ម៉ាស៊ីនដែល upload ខុសប្រក្រតី (ឧទាហរណ៍លើសពី 2 GB ក្នុងមួយម៉ោង) នឹងត្រូវផ្តាច់។

លុប agent (ត្រូវការសិទ្ធិ admin)៖ ដំណើរការ `python -m crosslab_agent uninstall` ពី folder ដំឡើង។ ឧទាហរណ៍លើ Linux៖

```bash
cd /opt/crosslab-agent && sudo PYTHONPATH=app venv/bin/python -m crosslab_agent uninstall
```

### Browser extension

វាជាអ្នករាយការណ៍វេបសាយដែលកំពុងប្រើ ឯកសារដែលដាក់ចូល Google Drive ឬ Telegram Web និងបិទវេបសាយតាមច្បាប់។ សាកល្បង៖ បើក `chrome://extensions` បើក Developer mode ចុច **Load unpacked** រួចជ្រើស folder `extension` ក្នុង zip របស់ agent។ សម្រាប់ម៉ាស៊ីនច្រើន ត្រូវដាក់វាលើ Chrome Web Store (unlisted) ហើយដំឡើងតាម Group Policy។

## ៣. Database

ប្តូរបន្ទាត់ `CROSSLAB_DATABASE_URL` ក្នុង `.env`។ បានតេស្តលើ SQLite, PostgreSQL 17, MariaDB 11 និង MySQL 8.4។ សម្រាប់ម៉ាស៊ីនលើសពី ២០ សូមប្រើ PostgreSQL ឬ MySQL។

```bash
python -m app.cli db status            # version បច្ចុប្បន្ន
python -m app.cli db upgrade           # ទៅ version ចុងក្រោយ
python -m app.cli db downgrade 0001    # ត្រឡប់ទៅ version ចាស់
python -m app.cli db backup            # SQLite ប៉ុណ្ណោះ
python -m app.cli db copy <url ថ្មី>    # ផ្ទេរទិន្នន័យទៅ engine ផ្សេង
```

មុន `db copy` សូមបិទ server។ Database គោលដៅត្រូវទទេ។ សម្រាប់ PostgreSQL និង MySQL សូមប្រើ `pg_dump` ឬ `mysqldump` ដើម្បី backup មុន upgrade។

បន្ថែម version ថ្មីពេលកែ `models.py`៖ `.venv/bin/alembic revision --autogenerate -m "ពិពណ៌នា"`។

## ៤. Update ពី Git

1. ដាក់កូដលើ Git ហើយដំឡើង server ដោយ `git clone`។
2. ដាក់អាសយដ្ឋាន repository ក្នុង **ការកំណត់**។
3. ពេលចេញ version ថ្មី សូមកែ file `VERSION` commit រួចបង្កើត tag ដូចជា `v1.1.0`។

Dashboard នឹងប្រាប់ពេលមាន version ថ្មី។ វាមិនដំឡើងដោយខ្លួនឯងទេ។ ដើម្បីដំឡើង សូម backup រួចដំណើរការ `python -m app.cli update` ហើយបើក server ឡើងវិញ។

## ៥. ការជូនដំណឹង និង Bot

កំណត់ Telegram, Slack, Discord និង Email ក្នុង **ការកំណត់** រួចចុចប៊ូតុងសាកល្បង។ ពាក្យបញ្ជា៖ `/status`, `/devices`, `/device`, `/hosts`, `/scan`, `/alerts`, `/block`, `/unblock`, `/lock`, `/restart`, `/shutdown`, `/message`, `/wake`។ `/block` ប្រើបានជាមួយ IP ឬ MAC នៃឧបករណ៍ដែលគ្មាន agent ដែរ បើបានភ្ជាប់ router។

- មានតែ user ID ដែលអ្នកបានដាក់ក្នុងបញ្ជីទេ ដែលអាចបញ្ជា bot បាន។
- Telegram ដំណើរការភ្លាម មិនត្រូវការ IP សាធារណៈ។
- Slack និង Discord ត្រូវការ HTTPS ពី internet មក `/hooks/slack` និង `/hooks/discord`។ សូមបើកតែផ្លូវពីរនេះ កុំបើក Dashboard ទាំងមូល។

## ៦. បណ្តាញ និង Router

**ស្វែងរកឧបករណ៍**៖ ចូល **បណ្តាញ > ស្កេនឥឡូវនេះ**។ ការស្កេនលើកដំបូងគ្រាន់តែរៀនថាមានអ្វីខ្លះ។ ពិនិត្យបញ្ជី ចុច "ទទួលស្គាល់" រួចបើកការស្កេនស្វ័យប្រវត្តិក្នុងការកំណត់។ ពីពេលនោះមក ឧបករណ៍ថ្មីនីមួយៗនឹងមានការជូនដំណឹង។

- Server ឃើញតែបណ្តាញដែលវានៅជាមួយ។ បើភ្ជាប់ router វាឃើញឧបករណ៍ទាំងអស់ដែល router ស្គាល់។
- បើ server ជា macOS ហើយការស្កេនប្រាប់ថារកមិនឃើញអ្វីសោះ សូមអនុញ្ញាត Python ក្នុង System Settings > Privacy & Security > Local Network។
- ទូរសព្ទភាគច្រើនប្រើ MAC ចៃដន្យ ដូច្នេះវាអាចបង្ហាញជាឧបករណ៍ថ្មីម្តងទៀតពេលប្តូរ MAC ហើយអាចគេចពីការបិទតាម MAC បាន។

**ភ្ជាប់ MikroTik (RouterOS 7)** ដើម្បីបិទអ៊ីនធឺណិត កំណត់ល្បឿន និងបិទវេបសាយលើឧបករណ៍ដែលគ្មាន agent។ ធ្វើតាមជំហានក្នុង [ROUTER-SETUP.md](ROUTER-SETUP.md)។

- CrossLab ប៉ះតែច្បាប់ដែល comment ផ្តើមដោយ `crosslab:`។ បើបិទការភ្ជាប់ វាលុបច្បាប់ទាំងនោះចេញវិញ។
- ការកំណត់ល្បឿនមិនមានប្រសិទ្ធភាពលើចរាចរណ៍ FastTrack ទេ។ សូមបិទច្បាប់ `fasttrack-connection` លើ router បើចង់កំណត់ល្បឿន។
- ការបិទវេបសាយតាម DNS មានប្រសិទ្ធភាពតែលើឧបករណ៍ដែលប្រើ router ជា DNS ហើយតែវេបសាយដែលបិទសម្រាប់គ្រប់ផ្នែក។
- ការបិទតាម router កាត់អ៊ីនធឺណិត ប៉ុន្តែមិនកាត់ការទាក់ទងគ្នារវាងម៉ាស៊ីនក្នុង switch តែមួយទេ។

### Lab 3D និងបញ្ជា

ទំព័រ **Lab 3D និងបញ្ជា** បង្ហាញផ្នែកនីមួយៗជាបន្ទប់ ហើយម៉ាស៊ីនជាតុ, server ជា rack, ឧបករណ៍គ្មាន agent ជាទូរសព្ទ។ ទិន្នន័យទាំងអស់ជារបស់ពិត និង update ដោយស្វ័យប្រវត្តិ។

- ចុចលើម៉ាស៊ីនដើម្បីមើល និងបញ្ជា។ Shift+ចុច ដើម្បីជ្រើសច្រើន។ អូសដើម្បីបង្វិល។
- **ផ្ទាំងបញ្ជា** ប្រើពាក្យដូច Telegram bot។ ត្រូវការតួនាទី IT ឡើងទៅ ហើយការបញ្ជានីមួយៗត្រូវបានកត់ត្រា។
- ទីតាំងតុត្រូវបានរៀបដោយស្វ័យប្រវត្តិ មិនមែនជាប្លង់បន្ទប់ពិតទេ។ មនុស្សនៅតុមានន័យថាម៉ាស៊ីន Online ប៉ុណ្ណោះ។

## ៧. របាយការណ៍ និងតួនាទី HR

**របាយការណ៍** បង្កើត PDF និង Excel តាមតម្រូវការ ឬស្វ័យប្រវត្តិប្រចាំថ្ងៃ សប្ដាហ៍ ខែ ហើយផ្ញើតាម Email។ ឯកសារត្រូវបាន encrypt លើ server។ តួនាទី **HR / Manager** មើលបានតែទិដ្ឋភាពរួម ផលិតភាព ប្រវត្តិលម្អិត និងរបាយការណ៍។ បុគ្គលិក IT មិនអាចមើលប្រវត្តិលម្អិត ឬរបាយការណ៍ទេ។

## ៨. អ្វីដែលបានសាកល្បង និងមិនទាន់

**បានសាកល្បងពិត**

- Linux (container)៖ ដំឡើងជា service, ផ្តាច់បណ្តាញ, បិទវេបសាយ និងកម្មវិធី, script, ដំឡើងកម្មវិធី, Watchdog, mTLS, update agent។
- macOS៖ អានព័ត៌មានម៉ាស៊ីន និងរូប tray ក្នុងរបៀប `--no-enforce`។
- Chromium៖ extension កត់ត្រាឯកសារ និងបិទវេបសាយ។
- macOS៖ agent 1.1.0 ភ្ជាប់ទៅ server ថ្មី ក្នុងរបៀប `--no-enforce`។
- PDF និង Excel ជាភាសាខ្មែរ។
- Linux (container)៖ ចាប់ port scan ជាមួយ packet ពិត។
- Database ទាំង ៤, ផ្ទេរ SQLite ទៅ PostgreSQL, update ពី Git tag។

**មិនទាន់សាកល្បង**

- **Windows ទាំងស្រុង**៖ បិទ USB, firewall, winget, service, tray។ សូមសាកលើម៉ាស៊ីន Windows មួយមុនប្រើពិត។
- macOS៖ ផ្តាច់បណ្តាញ, បិទ USB និង service។
- USB ពិត, បិទម៉ាស៊ីនពិត និង Wake-on-LAN ពិត។
- ការផ្ញើពិតទៅ Telegram, Slack, Discord និង Email។
- **Router MikroTik ពិត**៖ តេស្តតែជាមួយ server ក្លែងក្លាយដែលឆ្លើយដូច RouterOS។
- ការស្កេនបណ្តាញពេញលេញពី dashboard៖ macOS លើម៉ាស៊ីនតេស្តមិនទាន់អនុញ្ញាត Python។ តេស្តតែការអានបញ្ជី ARP ពិត។
- ការចាប់ network scan និង TCP flood ជាមួយចរាចរណ៍ពិត, ចំណងជើង window, clipboard, រូបថតតាមកាលកំណត់ និង Sleep លើអេក្រង់ពិត។ Logic ត្រូវបានតេស្ត ប៉ុន្តែមិនទាន់សាកលើម៉ាស៊ីនពិតទេ។
- ការថតអេក្រង់ពិត និងម៉ាស៊ីន ៥០ ដល់ ១០០ ក្នុងពេលតែមួយ។

**ដែនកំណត់**

- Wake-on-LAN ត្រូវបើកក្នុង BIOS ហើយ server ត្រូវនៅបណ្តាញជាមួយគ្នា។
- អ្នកដែលមានសិទ្ធិ admin លើម៉ាស៊ីនអាចលុប agent បាន។ Watchdog ជួយបើកវាឡើងវិញ និងជូនដំណឹង ប៉ុន្តែសូមកុំឱ្យអ្នកប្រើធម្មតាមានសិទ្ធិ admin។
- កំណត់ត្រា upload មានន័យថា ឯកសារត្រូវបានដាក់ចូលវេបសាយ មិនមែនបញ្ជាក់ថាផ្ញើចប់ទេ។
- ការចាប់ Scan និង DDoS មើលតែការភ្ជាប់ TCP ថ្មី ៣ វិនាទីក្នុង ១០ វិនាទី ហើយត្រូវការសិទ្ធិ admin (Windows ត្រូវការ Npcap)។ វាមិនចាប់ UDP flood ទេ។
- Clipboard, ចំណងជើង window និងប្រវត្តិ ត្រូវការ tray app។ លើ macOS ចំណងជើងត្រូវការសិទ្ធិ Accessibility។
- ចរាចរណ៍ខុសប្រក្រតីអាចជាការងារធម្មតា ដូចជា backup។ សូមបិទការផ្តាច់ស្វ័យប្រវត្តិក្នុងការកំណត់ជាមុន ហើយមើលការជូនដំណឹងមួយរយៈ មុនបើកវាវិញ។

## ៩. ឯកជនភាព

CrossLab កត់ត្រាឈ្មោះកម្មវិធី និងឈ្មោះវេបសាយ។ វាមិនកត់ត្រាអ្វីដែលវាយឡើយ។

មុខងារខាងក្រោម **បិទពីដំបូង** ហើយ admin ត្រូវបើកដោយខ្លួនឯងក្នុងការកំណត់៖ ប្រវត្តិតាមម៉ោង, ចំណងជើង window, អាសយដ្ឋានទំព័រ (គ្មានផ្នែកក្រោយ `?`), រូបថតអេក្រង់តាមកាលកំណត់ និងការពិនិត្យ clipboard។ ពេលបើក agent ប្រាប់អ្នកប្រើម្នាក់ៗម្តង ហើយ "IT អាចឃើញអ្វីខ្លះ?" ក្នុង tray បង្ហាញវាជានិច្ច។ អត្ថបទក្នុង clipboard មិនដែលចាកចេញពីម៉ាស៊ីនទេ៖ server ទទួលបានតែប្រភេទ ដូចជា "Card number"។ ការមើលប្រវត្តិ និងទាញយករបាយការណ៍ត្រូវបានកត់ក្នុងសវនកម្ម។

 ការថតអេក្រង់ត្រូវមានមូលហេតុ ជូនដំណឹងដល់អ្នកប្រើ ហើយកត់ក្នុងកំណត់ត្រាសវនកម្ម។ សូមជូនដំណឹងជាលាយលក្ខណ៍អក្សរដល់បុគ្គលិក ឬសិស្ស មុនដំឡើង ហើយពិនិត្យច្បាប់ក្នុងតំបន់។

## ១០. ភាសា

មាន ៥ ភាសា៖ English (`en`), ខ្មែរ (`km`), 中文 (`zh`), Tiếng Việt (`vi`), ລາວ (`lo`)។ អត្ថបទទាំងអស់នៅក្នុង JSON តាមទំព័រ៖

```text
web/src/langs/<ភាសា>/<ទំព័រ>.json      Dashboard (home, devices, settings, ...; common = ប្រើរួមគ្នា)
server/app/langs/<ភាសា>/report.json    របាយការណ៍ PDF និង Excel
server/app/langs/<ភាសា>/mobile.json    ទំព័រទូរសព្ទ
server/app/langs/<ភាសា>/agent.json     សារ និងទម្រង់ជំនួយលើម៉ាស៊ីនបុគ្គលិក
```

- **Dashboard**៖ ម្នាក់ៗជ្រើសភាសារបស់ខ្លួននៅខាងលើស្តាំ ឬនៅទំព័រ login។
- **បុគ្គលិក**៖ ការកំណត់ > ទូទៅ > ភាសាសម្រាប់បុគ្គលិក។ សារលើកុំព្យូទ័របង្ហាញភាសានោះ និងអង់គ្លេសខាងក្រោម។
- **កែពាក្យ**៖ កែតម្លៃក្នុង JSON។ កុំប្តូរ key ឬអ្វីក្នុង `{}`។ សម្រាប់ Dashboard ដំណើរការ `npm run build` ក្នុង `web`។ សម្រាប់ server បើកវាឡើងវិញ។
- **បន្ថែមភាសា**៖ ចម្លង folder `en` ទាំងពីរ បកប្រែ រួចបន្ថែមកូដភាសាទៅ `LANGUAGES` ក្នុង `web/src/i18n.ts`, `server/app/services/texts.py` និង `server/app/mobile/app.js`។ ក្នុង `web/src/start.tsx` បន្ថែមភាសានោះទៅ `ANTD`។
- `node check-langs.mjs` (ដំណើរការមុន build រាល់ដង) ប្រាប់បើមានឃ្លាបាត់។

ចំណងជើងការជូនដំណឹង ចម្លើយ bot/ផ្ទាំងបញ្ជា និងសារ error ពី server នៅជាអង់គ្លេស។

## ១១. តេស្ត

```bash
cd server && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest
cd server && ./run-db-tests.sh        # គ្រប់ database (ត្រូវការ Docker)
cd agent && python -m pytest
```
