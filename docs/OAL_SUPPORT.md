# Inventaris dukungan OAL

Dokumen ini mencatat sintaks yang dikenali oleh penerjemah pada `src/xtuml_java/oal`.
Sintaks yang belum dikenali menghasilkan entri `TODO` pada hasil translasi dan masuk ke
`GeneratedProject.todos`; compiler GUI memperlakukan daftar tersebut sebagai error.

## Sudah didukung

| Kelompok | Sintaks yang diuji / dikenali |
|---|---|
| Aksi dasar | assignment atribut dan variabel lokal, `return`, pemanggilan operasi, `invoke` |
| Kontrol alur | `if`, `elif`, `else`, `end if`, `for each ... in ...`, `while`, `end for`, `end while`, `break`, `continue`; keyword dikenali tanpa membedakan kapital |
| Instance dan relasi | `create object instance`, `delete object instance`, `select one/any/many`, `relate`, `unrelate`, navigasi `related by` |
| Event | `create event instance`, `generate` ke instance atau `self`, event berparameter, pengiriman tertunda `for <delay>` |
| Antar-komponen | `send Interface::Message(...)` dengan kontrak di root `interfaces` dan required port pada class pengirim; pesan masuk antrean Java `MessageBus` |
| Ekspresi | boolean (`and`, `or`, `not`), perbandingan, aritmetika, tanda unary, literal, akses atribut/parameter/event, enum, pemanggilan operasi |
| Fungsi koleksi/referensi | `empty`, `not_empty`, `cardinality` untuk referensi instance atau set instance |

## Belum didukung / batas yang diketahui

- Bridge ke external entity, pemanggilan function global, dan transform operation belum diterjemahkan karena model belum mendefinisikan external entity maupun kontrak transform.
- `send` saat ini memvalidasi interface, message, parameter, dan required port, lalu menaruh pesan pada antrean `MessageBus`. Binding otomatis ke implementasi port provided dan pengiriman melalui transport eksternal belum tersedia.
- Integrasi tanggal/waktu dan timer OAL belum tersedia.
- Operator atau fungsi OAL yang tidak tercantum di atas belum dijamin tersedia; bentuk yang tidak dikenal menjadi `TODO`.
- Penerjemah memakai parser sintaks khusus proyek, bukan parser penuh untuk seluruh grammar OAL. Bentuk ekuivalen yang berbeda ejaan atau tata letak dapat belum dikenali.
- Panggilan operasi yang tidak ditemukan di model dapat lolos dari pemeriksaan signature pada tahap translasi ekspresi; kompilasi Java dapat menjadi pemeriksaan akhirnya.
- `empty`, `not_empty`, dan `cardinality` dibatasi ke referensi instance, set instance, atau literal `null`; nilai primitif ditolak saat translasi.

## Tes perilaku

Tes di `tests/test_oal_statements.py` mencakup jalur positif yang dipakai model, penolakan tipe yang tidak cocok,
pelaporan bridge yang belum didukung sebagai `TODO`, dan keyword OAL yang ditulis dengan kapital berbeda.
