# Panduan training model (dikerjakan sendiri)

Urutan yang disarankan: kumpulkan data, latih model objek, latih pose (bila perlu), pasang, lalu ukur.
Semua perintah dijalankan di folder project dengan virtualenv aktif.

## 0. Sebelum mulai
- Butuh GPU. Tanpa GPU sendiri, pakai Google Colab (gratis, GPU terbatas).
- Video siswa adalah data pribadi. Minta izin sekolah/orang tua, dan jangan unggah
  ke dataset publik (di Roboflow, buat project **private** bila paketnya mendukung).

## 1. Kumpulkan data dari kamera yang sebenarnya
1. Pasang kamera di posisi yang akan dipakai (tinggi, sudut, cahaya sama).
2. Rekam beberapa sesi, minta relawan memperagakan: HP di meja dan di bawah meja,
   menoleh, bicara, tidur dengan kepala di meja, menunduk menulis (contoh **negatif** penting).
3. Ambil frame dari video, sekitar 1 frame per detik (Roboflow bisa melakukannya saat upload).
4. Sisihkan 2-3 video utuh yang **tidak** dipakai training. Ini untuk ujian akhir (langkah 5).

## 2. Model objek (HP sekarang, earpods/smartwatch nanti)
1. Cari dataset tambahan di Roboflow Universe atau Open Images: *Mobile phone*, *Headphones*, *Watch*.
2. Beri label kotak (bounding box) di Roboflow atau CVAT. Targetkan minimal ~300 contoh
   per kelas dari kamera Anda sendiri; makin beragam makin baik.
3. Ekspor format **YOLOv8/YOLO** ke `datasets/objects/` (berisi `data.yaml`, `train/`, `valid/`).
4. Latih:
   ```
   yolo detect train model=models/yolo26n.pt data=datasets/objects/data.yaml imgsz=960 epochs=100 batch=8
   ```
   Kehabisan memori GPU: turunkan `batch`.
5. Lihat `runs/detect/train/results.png` dan mAP50 per kelas. Kelas yang rendah butuh lebih banyak data.

**Penting:** aplikasi saat ini hanya membaca kelas nomor **67** (`cell phone` pada COCO,
lihat `ObjectEngine` di `src/models.py`). Model hasil training sendiri punya nomor kelas
berbeda (mulai 0), jadi **jangan dipasang dulu** tanpa perubahan kode kecil itu.
Kerjakan bersamaan dengan fitur earpods/smartwatch.

## 3. Fine-tune pose (hanya bila kepala-di-meja / menunduk masih sering salah)
1. Label 17 keypoint (format COCO) di CVAT. Titik yang tertutup ditandai tidak terlihat.
2. `data.yaml` harus memuat `kpt_shape: [17, 3]`.
3. Latih:
   ```
   yolo pose train model=models/yolo26n-pose.pt data=datasets/pose/data.yaml imgsz=640 epochs=100
   ```
Kerjanya jauh lebih berat daripada label kotak. Coba atur ambang dulu (langkah 5).

## 4. Pasang model baru
1. Salin `runs/.../weights/best.pt` ke `models/` dengan nama baru, misalnya `models/pose-kelas.pt`.
2. Di `config.yaml`, ubah `inference.model_pose` (atau `model_detect`).
3. Ekspor ulang agar cepat: `python tools/export_onnx.py` atau, untuk TensorRT,
   `python tools/export_engines.py`.

## 5. Ukur dan atur ambang
1. Buka halaman **Analysis**, unggah video ujian dari langkah 1.4.
   (Analisis video memakai aturan yang sama dengan live.)
2. Tulis manual apa yang seharusnya terdeteksi, lalu bandingkan:
   - **Terlewat**: turunkan ambang atau waktu tahan aturan tersebut.
   - **Salah alarm**: naikkan.
3. Ubah nilainya di `config.yaml` bagian `thresholds` (deteksi) atau `suspicion` (poin dan perekaman).
4. Ubah satu nilai per percobaan agar tahu mana yang berpengaruh.

## 6. Lanjutan: klasifikasi gerakan mencurigakan (garis besar saja)
Kumpulkan urutan keypoint (2-3 detik) dari video yang sudah diberi label "normal" /
"mencurigakan", lalu latih model kecil (1D-CNN atau LSTM). Perlu ratusan contoh per kelas,
dan perlu kode tambahan untuk mengekspor keypoint serta menjalankan modelnya. Belum ada di project.
