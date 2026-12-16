# Import UML XMI

Selain JSON xtUML, loader menerima UML 2.x XMI (`.xmi` atau `.xml`). Import saat ini
memetakan class, atribut, operasi dan parameter, enumeration, binary/association class,
multiplicity, serta generalization ke IR yang sama dengan loader JSON.

XMI state machine dan body activity/OAL belum dipetakan. Jika ditemukan, loader memberi
peringatan; model struktural tetap dapat dibuka dan dikompilasi. Posisi, warna, dan tata
letak visual asli dari alat pemodelan juga tidak dipertahankan—diagram dibangun ulang
dengan layout aplikasi ini. Signature operasi tanpa body diberi stub Java bernilai default
dan peringatan agar hasil tetap bisa dikompilasi. XMI vendor-specific dapat memakai extension
yang belum dikenal.
