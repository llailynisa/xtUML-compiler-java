# Inventaris dukungan OAL

Dokumen ini mencatat sintaks yang dikenali oleh penerjemah pada `src/xtuml_java/oal`.
Sintaks yang belum dikenali menghasilkan entri `TODO` pada hasil translasi dan masuk ke
`GeneratedProject.todos`; compiler GUI memperlakukan daftar tersebut sebagai error.

## Sudah didukung

| Kelompok | Sintaks yang diuji / dikenali |
|---|---|
| Aksi dasar | assignment atribut dan variabel lokal, `return`, pemanggilan operasi, `invoke` |
| Kontrol alur | `if`, `elif`, `else`, `end if`, `for each ... in ...`, `while`, `end for`, `end while`, `break`, `continue`; keyword dikenali tanpa membedakan kapital |
| Instance dan relasi | `create object instance`, `delete object instance`, `select one/any/many`, `relate`, `unrelate`, navigasi `related by`, relationship phrase |
| Event | `create event instance`, `generate` ke instance, state machine class/assigner, atau creator, event berparameter, pengiriman tertunda `for <delay>` |
| Antar-komponen | `send Interface::Message(...)` dengan kontrak di root `interfaces` dan required port pada class pengirim; pesan masuk antrean Java `MessageBus` |
| External calls | `bridge EE::operation(...)` dengan deklarasi `external_entities` dan `transform Class::operation(...)` dengan deklarasi `transforms`; keduanya dipetakan ke static Java method |
| Ekspresi | boolean (`and`, `or`, `not`), perbandingan, aritmetika, tanda unary, literal, akses atribut/parameter/event, enum, pemanggilan operasi |
| Fungsi koleksi/referensi | `empty`, `not_empty`, `cardinality` untuk referensi instance atau set instance |

Daftar reserved word BridgePoint OAL berjumlah 52 dan dicatat di `OAL_KEYWORDS` pada
`src/xtuml_java/ir/model.py`. Keyword dikenali di bentuk sintaks yang didukung; kata
seperti `by`, `to`, `of`, dan `using` merupakan bagian dari statement, bukan statement
mandiri.

Contoh deklarasi pemetaan:

```json
{
  "external_entities": [{
    "name": "MathOps",
    "java_class": "java.lang.Math",
    "bridges": [{
      "name": "abs",
      "params": [{"name": "value", "type": "integer"}],
      "return_type": "integer"
    }]
  }],
  "transforms": [{
    "class_name": "Worker",
    "name": "normalize",
    "java_class": "com.example.WorkerTransforms",
    "java_method": "normalize",
    "params": [{"name": "value", "type": "integer"}],
    "return_type": "integer"
  }]
}
```

State machine dengan scope `"class"` atau `"assigner"` menjadi tujuan singleton
`<Class>.CLASS_STATE`. Tujuan `creator` membuat instance baru lalu mengirim creation event
ke instance tersebut. Event dapat memiliki `label` agar event label OAL seperti `S1`
dipetakan ke nama event model.

## Belum didukung / batas yang diketahui

- Bridge hanya mendukung method Java static dengan signature yang dideklarasikan; function global yang tidak terdaftar tidak diterjemahkan.
- `send` saat ini memvalidasi interface, message, parameter, dan required port, lalu menaruh pesan pada antrean `MessageBus`. Binding otomatis ke implementasi port provided dan pengiriman melalui transport eksternal belum tersedia.
- `date("YYYY-MM-DD")` dan `timestamp("...Z")` adalah literal khusus proyek, bukan literal pada daftar reserved word OAL. Built-in current-time API dan timer OAL belum tersedia.
- `cardinality` menerima instance reference maupun set, sedangkan OAL Reference mendefinisikannya untuk instance set.
- Operator atau fungsi OAL yang tidak tercantum di atas belum dijamin tersedia; bentuk yang tidak dikenal menjadi `TODO`.
- Penerjemah memakai parser sintaks khusus proyek, bukan parser penuh untuk seluruh grammar OAL. Bentuk ekuivalen yang berbeda ejaan atau tata letak dapat belum dikenali.
- Panggilan operasi yang tidak ditemukan di model dapat lolos dari pemeriksaan signature pada tahap translasi ekspresi; kompilasi Java dapat menjadi pemeriksaan akhirnya.
- `empty`, `not_empty`, dan `cardinality` dibatasi ke referensi instance, set instance, atau literal `null`; nilai primitif ditolak saat translasi.

## Tes perilaku

Tes di `tests/test_oal_statements.py` mencakup jalur positif yang dipakai model, penolakan tipe yang tidak cocok,
pelaporan pemanggilan bridge tanpa deklarasi sebagai `TODO`, pemetaan bridge/transform, dan keyword OAL yang ditulis dengan kapital berbeda.
