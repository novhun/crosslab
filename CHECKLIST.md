# CrossLab 1.13.0 – Checklist

- ✅ មាន និងមានតេស្ត
- 🟡 មាន ប៉ុន្តែមិនទាន់សាកលើឧបករណ៍ពិត
- 🆕 បន្ថែមក្នុង 1.1.0 ដល់ 1.6.0

**Windows ទាំងមូលមិនទាន់សាកលើម៉ាស៊ីនពិត** ដូច្នេះមុខងារ agent លើ Windows ទាំងអស់គួរចាត់ទុកជា 🟡។

## ១. Network (Agentless)

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| Device Discovery & Inventory | 🟡 🆕 | បណ្តាញ។ IP, Hostname, ប្រភេទ, សេវាដែលបើក ដោយគ្មាន router។ MAC និងក្រុមហ៊ុនផលិត៖ បើ server លើ macOS ត្រូវការ agent 1.11 ឬ router |
| Internet Access Control | 🟡 🆕 | បណ្តាញ > បិទ។ MikroTik, TP-Link Omada, UniFi, Cisco Meraki។ ម៉ាស៊ីនមាន agent អាចផ្តាច់ដោយគ្មាន router |
| Bandwidth Shaping | 🟡 🆕 | តាមឧបករណ៍ ឬផ្នែក។ ត្រូវការ MikroTik |
| DNS / Web & App Filtering | ✅ / 🟡 🆕 | Agent បិទវេបសាយ និងកម្មវិធី។ Router DNS (🆕 🟡) សម្រាប់ឧបករណ៍គ្មាន agent |
| Rogue Device Detection | ✅ 🆕 | Alert និងបិទស្វ័យប្រវត្តិ (ជាជម្រើស) |
| Network Anomaly Detection | ✅ / 🟡 🆕 | Upload ខុសប្រក្រតី ✅។ Port scan 🆕 ✅ (Linux)។ Network scan, TCP flood 🆕 🟡 |

## ២. Asset & Health

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| Hardware Inventory & Change Alert | ✅ | ម៉ាស៊ីន > គ្រឿងបន្លាស់ |
| Real-time Performance | ✅ | រៀងរាល់ ៦០ វិនាទី។ macOS អានកម្តៅមិនបាន |
| Predictive Alerts | ✅ | Disk > 90%, ព្យាករ Disk ពេញ, CPU ក្តៅ, ថ្ម |
| អ្នកប្រើ និងការ login តាមម៉ាស៊ីន | ✅ 🆕 | ចាត់អ្នកប្រើម្នាក់ ឬច្រើននាក់ឱ្យម៉ាស៊ីន, ត្រូវ/មិនបាច់ login តាមម៉ាស៊ីន, ឈ្មោះអ្នកកំពុងប្រើក្នុងបញ្ជីម៉ាស៊ីន និង Lab 3D |
| ភ្ជាប់វិញពេលប្តូរ IP ឬបណ្តាញ 🆕 | 🟡 | Agent រក server ដោយខ្លួនឯង និង server ហៅម៉ាស៊ីនដែលបាត់។ សាកលើ Linux ក្នុងបណ្តាញ container ពីរ, មិនទាន់សាកលើ Windows និង macOS |
| ជ្រើសភាសា និងពិនិត្យ update ពី icon របស់ agent 🆕 | 🟡 | 5 ភាសា។ មិនទាន់សាក menu លើ Windows ពិត |
| ម៉ាស៊ីនដែលបានលុប សុំភ្ជាប់វិញ 🆕 | 🟡 | Admin យល់ព្រមឬបដិសេធ។ សាកជាមួយ agent ពិតលើ Linux, មិនទាន់សាកលើ Windows និង macOS |
| Desktop app installer 🆕 | 🟡 | `.exe`, `.dmg`, `.deb`, `.tar.gz` ដោយ `build.py`។ `.deb` សាកពេញលេញ, `.exe` និង `.dmg` មិនទាន់ដំឡើងលើម៉ាស៊ីនពិត |
| កំណត់កម្មវិធីតាមអ្នកប្រើ 🆕 | 🟡 | ផ្នែក និងអ្នកប្រើ > កែ > «តែកម្មវិធីខាងក្រោម»។ មិនទាន់សាកលើ Windows ពិត |
| Software Inventory & License | ✅ | កម្មវិធី និង License។ Icon ពិត 🆕 (macOS ✅, Windows និង Linux 🟡) |

## ៣. Productivity

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| App Tracking | ✅ | ផលិតភាព |
| Window Title | 🟡 🆕 | បិទពីដំបូង។ ការកំណត់ > ការតាមដានលម្អិត |
| Web Browsing History | 🟡 🆕 | Domain និងម៉ោង, URL ជាជម្រើស។ ត្រូវការ browser extension |
| Productivity Categorization | ✅ 🆕 | ពិន្ទុជាភាគរយ |
| Idle Time | ✅ | ផលិតភាព > ពេលទំនេរ |
| Screenshot | ✅ / 🟡 🆕 | តាមតម្រូវការ ✅។ តាមកាលកំណត់ 🆕 🟡 |

## ៤. DLP

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| USB Whitelisting | 🟡 | ការពារទិន្នន័យ |
| File Transfer Logging | ✅ | USB និង Cloud (Cloud ត្រូវការ extension) |
| Clipboard Monitoring | 🟡 🆕 | បិទពីដំបូង។ លេខកាត, private key, ពាក្យកំណត់ដោយ admin។ មិនផ្ញើអត្ថបទ |

## ៥. Remote Control

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| Shutdown, Restart, Lock | 🟡 | បញ្ជាពីចម្ងាយ |
| Sleep | 🟡 🆕 | បញ្ជាពីចម្ងាយ |
| Scheduled Power & WoL | 🟡 | កាលវិភាគបិទបើក |
| Remote Terminal | ✅ / 🟡 🆕 | macOS ✅ (Linux ប្រើកូដដូចគ្នា)។ Windows 🟡 |
| Remote Screen & Control | 🟡 🆕 | ត្រូវមានការយល់ព្រមពីអ្នកប្រើ។ មិនទាន់សាកលើអេក្រង់ពិត |
| Remote Script | ✅ | បញ្ជាពីចម្ងាយ |
| Software Deployment & Patching | ✅ | Linux ✅។ Windows និង macOS 🟡 |
| Broadcast Messaging | ✅ | ទាំងអស់ ឬតាមផ្នែក |
| Self-Healing Agent | ✅ | Watchdog។ អ្នកមានសិទ្ធិ admin នៅតែអាចលុបបាន |

## ៦. Policy

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| Department Policies | ✅ | ច្បាប់តាមផ្នែក |
| គណនីអ្នកប្រើ និងម៉ោងប្រើ | ✅ / 🟡 🆕 | Login, ម៉ោងក្នុងមួយថ្ងៃ, ប្តូរពាក្យសម្ងាត់, ស្នើបន្ថែមម៉ោង។ Linux ✅។ Windows និង macOS 🟡 |
| Time-Based Rules | ✅ 🆕 | ច្បាប់ដែលមានម៉ោងឈ្នះច្បាប់ពេញមួយថ្ងៃជានិច្ច ដូច្នេះ "អនុញ្ញាត ១២:០០–១៣:០០" ដំណើរការមិនថាបង្កើតមុន ឬក្រោយ |

## ៧. Security

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| TLS / WSS | ✅ | Router ក៏ត្រូវការ HTTPS និង certificate ដែលបានផ្ទៀងផ្ទាត់ |
| mTLS + API Token | ✅ | |
| Admin RBAC | ✅ 🆕 | Admin, IT, សវនករ, អ្នកមើល, HR / Manager 🆕 |
| Audit Logs | ✅ | រកឃើញការកែប្រែ។ មើលប្រវត្តិ និងរបាយការណ៍ក៏ត្រូវកត់ត្រា 🆕 |

## ៨. Dashboard & Integrations

| មុខងារ | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| Web Dashboard | ✅ 🆕 | ៥ ភាសា៖ អង់គ្លេស ខ្មែរ ចិន វៀតណាម ឡាវ (ចិន វៀតណាម ឡាវ គួរឱ្យម្ចាស់ភាសាពិនិត្យ) |
| Lab 3D & Console | ✅ 🆕 | មើល និងបញ្ជាម៉ាស៊ីនក្នុង 3D ឬវាយពាក្យបញ្ជា |
| Automated Reports | ✅ 🆕 | PDF និង Excel។ ការផ្ញើ Email ពិត 🟡 |
| ChatOps | 🟡 🆕 | បន្ថែម `/lock` `/restart` `/message` `/hosts` `/scan` |
| IT Ticketing | ✅ | ពី System Tray |

## ៩. Client តាម OS

| OS | ស្ថានភាព | កន្លែង និងដែនកំណត់ |
| --- | --- | --- |
| Linux | ✅ / 🟡 🆕 | ដំឡើងមួយបន្ទាត់ជោគជ័យលើ Ubuntu 24.04, Debian 12 និង 13 (container)។ Agent ដំណើរការលើ Alpine និង Rocky 9។ Fedora, openSUSE និង Arch មិនទាន់បញ្ជាក់ ក៏ដូចជាការចាប់ផ្តើមជា service តាម OpenRC |
| macOS | 🟡 🆕 | Agent ដំណើរការក្នុងរបៀបមើលប៉ុណ្ណោះ។ ការដំឡើងមួយបន្ទាត់មិនទាន់សាកពេញ |
| Windows | 🟡 🆕 | Script ដំឡើងមិនទាន់សាកលើ Windows ពិត |
| Android, iOS, ChromeOS | 🟡 🆕 | ទំព័រ web សាកក្នុង browser ដែលធ្វើត្រាប់ទូរសព្ទ។ មិនទាន់សាកលើទូរសព្ទពិត |
