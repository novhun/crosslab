# ភ្ជាប់ MikroTik ជាមួយ CrossLab – ធ្វើនៅការិយាល័យ

ប្រហែល ៣០ នាទី។ សូមធ្វើក្រៅម៉ោងមានគេប្រើច្រើន។ បើជំហានណាខុសពីអ្វីដែលសរសេរ **សូមឈប់ត្រង់នោះ** ហើយផ្ញើសារ error មកខ្ញុំ។

> ពាក្យបញ្ជាខាងក្រោមផ្ទៀងផ្ទាត់ជាមួយ [ឯកសារ MikroTik](https://manual.mikrotik.com/docs/developer-guides/rest-api/) (RouterOS 7.26)។ CrossLab ខ្លួនវាតេស្តបានតែជាមួយ router ក្លែងក្លាយ នេះជាលើកដំបូងលើ router ពិត។

## មុនចេញទៅ
- [ ] កុំព្យូទ័រដែលដំណើរការ server CrossLab និងខ្សែ LAN
- [ ] ពាក្យសម្ងាត់ admin របស់ MikroTik និងកម្មវិធី WinBox
- [ ] ទូរសព្ទផ្ទាល់ខ្លួនមួយសម្រាប់សាក

## ១. ពិនិត្យបណ្តាញ
ចរាចរណ៍ត្រូវឆ្លងកាត់ MikroTik ទើបវាអាចបិទបាន៖

```text
Internet → (modem) → MikroTik → switch / Wi-Fi → កុំព្យូទ័រ + server CrossLab
```

ភ្ជាប់ server CrossLab ទៅបណ្តាញនោះ។ លើ Mac មើល gateway៖

```bash
route -n get default | grep gateway
```

វាត្រូវជា IP របស់ MikroTik។ បើជា IP របស់ឧបករណ៍ផ្សេង សូមឈប់។ កត់ទុក៖
- `ROUTER_IP` = gateway ខាងលើ (ឧ. 192.168.88.1)
- `SERVER_IP` = IP របស់កុំព្យូទ័រ CrossLab (`ipconfig getifaddr en0`)

## ២. ពិនិត្យ router (មិនប្តូរអ្វី)
WinBox > New Terminal៖

```text
/system resource print
/ip service print
/ip firewall filter print where action=fasttrack-connection
```

- [ ] `version` ចាប់ពី **7** (ល្អបំផុត version stable ចុងក្រោយ)។ បើ 6.x សូមឈប់ ត្រូវ upgrade ជាមុន។
- [ ] `www-ssl` មិនទាន់មានអ្នកប្រើ។ បើវាបើក និងមាន certificate រួចហើយ សូមឈប់ ព្រោះជំហានទី ៤ នឹងប្តូរវា។

## ៣. Backup
```text
/system backup save name=before-crosslab
/export file=before-crosslab
```
- [ ] បើក Files ក្នុង WinBox ហើយអូសឯកសារទាំងពីរមកកុំព្យូទ័រ។

## ៤. HTTPS និងគណនីដាច់ដោយឡែក
ប្តូរ `ROUTER_IP` និង `SERVER_IP` ឱ្យអស់ មុនបិទភ្ជាប់។ ធ្វើម្តងមួយបន្ទាត់។

```text
/certificate add name=crosslab common-name=ROUTER_IP subject-alt-name=IP:ROUTER_IP key-usage=digital-signature,key-encipherment,tls-server days-valid=3650
/certificate sign crosslab
```
រង់ចាំប្រហែល ៥ វិនាទី រួច៖

```text
/ip service set www-ssl certificate=crosslab tls-version=only-1.2 address=SERVER_IP/32 disabled=no
/user group add name=crosslab policy=read,write,api,rest-api
/user add name=crosslab group=crosslab address=SERVER_IP/32 password="ពាក្យសម្ងាត់វែងថ្មី"
```

- ប្រើពាក្យសម្ងាត់ថ្មី មិនមែនរបស់ admin ទេ។ **កុំផ្ញើវាមកខ្ញុំ។**
- `address=SERVER_IP/32` មានន័យថាមានតែ server CrossLab ទេដែលចូលបាន។ ដូច្នេះត្រូវឱ្យ IP នោះថេរ៖ IP > DHCP Server > Leases > ចុចលើ server > **Make Static**។

មើល fingerprint របស់ certificate ហើយទុកអេក្រង់នេះបើក៖

```text
/certificate print detail where name=crosslab
```

## ៥. ភ្ជាប់ក្នុង CrossLab
បិទ server ចាស់ (Ctrl+C) រួចបើកវិញ៖

```bash
cd ~/Desktop/crosslab/server && .venv/bin/python -m app.cli run
```

ចូល **ការកំណត់ > បណ្តាញ និង Router**៖
1. អាសយដ្ឋាន `https://ROUTER_IP`, Username `crosslab`, ពាក្យសម្ងាត់ជំហានទី ៤, បើក «បើកប្រើ»។ **ទុក SHA-256 ទទេ។**
2. ចុច **រក្សាទុក និងសាកល្បង**។ វានឹងបង្ហាញសារក្រហមជាមួយលេខ ៦៤ តួ។ នេះធម្មតា។
3. ប្រៀបធៀបលេខនោះជាមួយ `fingerprint` លើ router។ **បើខុស សូមឈប់។**
4. បើដូចគ្នា បិទភ្ជាប់វាក្នុងប្រអប់ SHA-256 រួចចុចម្តងទៀត។
- [ ] វាបង្ហាញឈ្មោះ router និង version RouterOS

## ៦. ស្កេន
ចូល **បណ្តាញ > ស្កេនឥឡូវនេះ**។
- [ ] ឃើញឧបករណ៍ និងឈ្មោះរបស់វា
- [ ] ពិនិត្យបញ្ជី រួចទទួលស្គាល់ឧបករណ៍របស់អ្នក

កុំទាន់បើក «បិទឧបករណ៍ថ្មីដោយស្វ័យប្រវត្តិ»។

## ៧. សាកលើទូរសព្ទរបស់អ្នក
បិទ Private / Random MAC សម្រាប់ Wi-Fi នោះជាមុន ហើយបិទ 4G/5G។

| សាក | របៀប | លទ្ធផលត្រូវបាន |
| --- | --- | --- |
| បិទ | បណ្តាញ > ទូរសព្ទ > បិទ រង់ចាំ ១០ វិនាទី | ទូរសព្ទគ្មានអ៊ីនធឺណិត ឧបករណ៍ផ្សេងធម្មតា |
| បើកវិញ | បើកវិញ | អ៊ីនធឺណិតមកវិញ |
| ល្បឿន | កែ > Download 5000, Upload 2000 | speedtest ប្រហែល 5 / 2 Mbps |
| វេបសាយ | ច្បាប់តាមផ្នែក > បិទវេបសាយមួយសម្រាប់ទាំងអស់គ្នា | វេបសាយនោះបើកមិនបាន |

**ល្បឿនមិនថយ?** FastTrack រំលង queue។ បិទវា (CPU របស់ router នឹងធ្វើការច្រើនជាងមុន)៖

```text
/ip firewall filter disable [find action=fasttrack-connection]
```

**វេបសាយនៅតែបើក?** ទូរសព្ទត្រូវប្រើ router ជា DNS។ ពិនិត្យ DNS ក្នុង `/ip dhcp-server network print` និង `/ip dns print` (`allow-remote-requests: yes`)។ បើក router ជា DNS តែពេលវាមាន firewall បិទ port 53 ពី internet។ បិទ Private DNS លើទូរសព្ទ ហើយរង់ចាំ cache អស់។

## ៨. ត្រឡប់ក្រោយ
បិទ «បើកប្រើ» ក្នុង CrossLab៖ វាលុបច្បាប់របស់ខ្លួនចេញពី router។ បើ CrossLab ទៅ router មិនដល់ វាយលើ router៖

```text
/ip firewall raw remove [find comment~"^crosslab:"]
/queue simple remove [find comment~"^crosslab:"]
/ip dns static remove [find comment~"^crosslab:"]
/ip firewall filter enable [find action=fasttrack-connection]
```

បន្ទាត់ចុងក្រោយសម្រាប់តែពេលអ្នកបានបិទ FastTrack នៅជំហានទី ៧។

## Error ដែលអាចជួប
| សារ | មូលហេតុ |
| --- | --- |
| The router did not answer | IP ខុស, `www-ssl` បិទ, ឬ IP របស់ server មិនត្រូវនឹង `address=` |
| refused the username or password | ពាក្យសម្ងាត់ខុស, group ខ្វះ `api` ឬ `rest-api`, ឬ IP server ខុស |
| certificate is not the one in Settings | Certificate ត្រូវបានប្តូរ ឬមានគេនៅកណ្តាល។ ផ្ទៀងផ្ទាត់ម្តងទៀត |
| no network neighbours | macOS៖ អនុញ្ញាត Python ក្នុង Privacy & Security > Local Network |
