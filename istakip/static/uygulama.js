'use strict';
const $ = (s, k = document) => k.querySelector(s);
const $$ = (s, k = document) => [...k.querySelectorAll(s)];
const govde = document.body;

/* ---------- bildirimler ---------- */
function bildir(metin, tur = '', adres = '') {
  const b = document.createElement(adres ? 'a' : 'div');
  b.className = 'bildirim ' + tur;
  b.textContent = metin;
  if (adres) b.href = adres;
  $('#bildirimler').append(b);
  setTimeout(() => b.remove(), 9000);
}
$$('.bildirim').forEach(b => setTimeout(() => b.remove(), b.classList.contains('hata') ? 12000 : 5000));

const bildirimVar = 'Notification' in window && window.isSecureContext;
function masaustu(baslik, metin, adres) {
  if (!bildirimVar || Notification.permission !== 'granted') return;
  try {
    const n = new Notification(baslik, { body: metin, icon: '/static/ikon-192.png', tag: baslik + metin });
    n.onclick = () => { window.focus(); location.href = adres; };
  } catch { /* bazı mobil tarayıcılar desteklemez */ }
}
const bAyar = $('#bildirim-ayar');
if (bAyar && bildirimVar && Notification.permission !== 'denied') {
  bAyar.hidden = false;
  const d = $('#bildirim-ac');
  const guncel = () => { if (Notification.permission === 'granted') { d.textContent = 'Bildirimler açık'; d.disabled = true; } };
  guncel();
  d.onclick = () => Notification.requestPermission().then(guncel);
}

/* Önceki görülenlerle karşılaştırıp yalnızca yenileri bildirir */
function yenileri(anahtar, liste) {
  let eski = null;
  try { eski = JSON.parse(localStorage.getItem(anahtar)); } catch { /* bozuk kayıt */ }
  try { localStorage.setItem(anahtar, JSON.stringify(liste.map(x => x[0]))); } catch { return []; }
  return Array.isArray(eski) ? liste.filter(x => !eski.includes(x[0])) : [];
}
function haberVer(yeni, tek, cok, tur, tekAdres, cokAdres) {
  if (!yeni.length) return;
  const metin = yeni.length === 1 ? yeni[0][1] : `${yeni.length} ${cok}`;
  const adres = yeni.length === 1 ? tekAdres + yeni[0][0] : cokAdres;
  bildir(`${tek}: ${metin}`, tur, adres);
  masaustu(tek, metin, adres);
}

/* ---------- canlı yenileme ---------- */
let rev = govde.dataset.rev, koptu = false, surum = null;
const mesgul = () => {
  const a = document.activeElement;
  return (a && a.closest('#icerik') && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) ||
    $$('#icerik input:not([type=hidden]):not([type=search]), #icerik textarea').some(x => x.type === 'checkbox' || x.type === 'radio' ? x.checked !== x.defaultChecked : x.value !== x.defaultValue);
};
async function yenile() {
  const y = await fetch(location.href);
  if (!y.ok || y.redirected) return location.reload();
  const yeni = new DOMParser().parseFromString(await y.text(), 'text/html');
  const eski = $('#icerik'), hedef = $('#icerik', yeni);
  if (!hedef || mesgul()) return;
  const kay = $$('.pano, [data-kaydir]').map(x => [x.scrollLeft, x.scrollTop]);
  eski.innerHTML = hedef.innerHTML;
  $$('.pano, [data-kaydir]').forEach((x, i) => { if (kay[i]) [x.scrollLeft, x.scrollTop] = kay[i]; });
  govde.dataset.csrf = yeni.body.dataset.csrf;
  rev = yeni.body.dataset.rev;
  saatYaz();
}
async function yokla() {
  try {
    const y = await fetch('/api/durum');
    if (y.status === 401) return location.reload();
    const d = await y.json();
    if (koptu) { koptu = false; bildir('Bağlantı yeniden kuruldu', 'tamam'); }
    if (surum && surum !== d.surum && !mesgul()) return location.reload();
    surum = d.surum;
    $$('[data-sayi]').forEach(r => { const n = d.sayilar[r.dataset.sayi]; r.textContent = n; r.hidden = !n; });
    haberVer(yenileri('hazir', d.hazir), 'İş hazır', 'iş emri', 'tamam', '/isler/', '/isler?s=hazir');
    haberVer(yenileri('azalan', d.azalan), 'Stok azaldı', 'ürün', 'stok', '/stok/', '/stok?s=azalan');
    if (d.rev !== rev && $('[data-canli]') && !mesgul()) await yenile();
  } catch {
    if (!koptu) { koptu = true; bildir('Programa ulaşılamıyor, yeniden deneniyor…', 'hata'); }
  }
}
if (!$('.orta')) { yokla(); setInterval(yokla, 8000); }

/* ---------- güncelleme bekleme sayfası ---------- */
const gunc = $('[data-guncelleniyor]');
if (gunc) {
  const basla = Date.now();
  const t = setInterval(async () => {
    try {
      const d = await (await fetch('/saglik', { cache: 'no-store' })).json();
      if (d.surum !== gunc.dataset.guncelleniyor) { clearInterval(t); location.href = '/ayarlar'; return; }
    } catch { /* yeniden başlıyor */ }
    if (Date.now() - basla > 180000) { clearInterval(t); location.href = '/ayarlar'; }
  }, 2000);
}

/* ---------- onay, çift gönderme, otomatik gönderme ---------- */
document.addEventListener('click', e => {
  const d = e.target.closest('[data-onay]');
  if (d && !confirm(d.dataset.onay)) e.preventDefault();
});
let kaydediliyor = false;
document.addEventListener('submit', e => {
  if (e.defaultPrevented || e.target.method !== 'post') return;
  if (e.target.dataset.gitti) return e.preventDefault();
  e.target.dataset.gitti = '1';
  kaydediliyor = true;
});
window.addEventListener('pageshow', () => { $$('form[data-gitti]').forEach(f => delete f.dataset.gitti); kaydediliyor = false; });
document.addEventListener('change', e => { if (e.target.matches('[data-gonder]')) e.target.form.requestSubmit(); });
window.addEventListener('beforeunload', e => { if ($('[data-koru]') && !kaydediliyor && mesgulForm()) e.preventDefault(); });
const mesgulForm = () => $$('[data-koru] input:not([type=hidden]), [data-koru] textarea').some(x => x.type === 'checkbox' ? x.checked !== x.defaultChecked : x.value !== x.defaultValue);

/* ---------- ürün / müşteri önerileri ---------- */
let oneri = null;  // {girdi, kutu, veri, secili}
function oneriKapat() { if (oneri) { oneri.kutu.remove(); oneri = null; } }
function oneriSec(i) {
  const { girdi, veri } = oneri, v = veri[i];
  if (girdi.dataset.oner === 'urunler') {
    const satir = girdi.closest('.kalem');
    girdi.value = v.ad;
    $('[name=urun_id]', satir).value = v.id;
    $('[name=birim_miktar]', satir).value = trYaz(v.birim_miktar);
    $('[name=birim]', satir).value = v.birim;
    satir.dataset.fiyatlar = JSON.stringify(v.fiyatlar);
    if (satir.matches('.teklif-kalem')) { elleYap(satir, false); fiyatKoy(satir); }
    kesimBak(satir);
    $('.stok-bilgi', satir).textContent = `${v.kod} · kullanılabilir: ${v.kullanilabilir.toLocaleString('tr-TR')}`;
    $('[name=adet]', satir).focus();
  } else {
    girdi.value = v.ad;
    for (const a of ['yetkili', 'telefon', 'adres']) { const h = girdi.form.elements[a]; if (h) h.value = v[a]; }
  }
  oneriKapat();
}
function oneriIsaretle(i) {
  oneri.secili = i;
  [...oneri.kutu.children].forEach((c, j) => { c.setAttribute('aria-selected', j === i); if (j === i) c.scrollIntoView({ block: 'nearest' }); });
}
let bekleyen, sira = 0;
document.addEventListener('input', e => {
  const g = e.target;
  if (!g.dataset.oner) return;
  if (g.dataset.oner === 'urunler') {
    const s = g.closest('.kalem');
    if ($('[name=urun_id]', s).value) {  // seçili ürün bırakıldı: onun ölçü ve fiyatı da gitsin
      for (const a of ['urun_id', 'birim_miktar', 'birim', 'birim_fiyat']) { const h = $(`[name=${a}]`, s); if (h) h.value = ''; }
      s.dataset.fiyatlar = '[]';
    }
    $('.stok-bilgi', s).textContent = g.value.trim() ? 'Listeden seçilmezse stoktan düşülmez' : '';
  }
  clearTimeout(bekleyen);
  const no = ++sira;
  bekleyen = setTimeout(async () => {
    let veri = [];
    try { veri = g.value.trim() ? await (await fetch(`/api/${g.dataset.oner}?q=${encodeURIComponent(g.value)}`)).json() : []; } catch { return; }
    if (no !== sira || document.activeElement !== g) return;
    oneriKapat();
    if (!Array.isArray(veri) || !veri.length) return;
    const kutu = document.createElement('div');
    kutu.className = 'oneriler';
    kutu.setAttribute('role', 'listbox');
    veri.forEach((v, i) => {
      const d = document.createElement('div'), s = document.createElement('small');
      d.setAttribute('role', 'option');
      d.append(v.ad);
      s.textContent = g.dataset.oner === 'urunler' ? `${v.kod} · kullanılabilir ${v.kullanilabilir.toLocaleString('tr-TR')}` : [v.yetkili, v.adres].filter(Boolean).join(' · ');
      d.append(s);
      d.onmousedown = ev => { ev.preventDefault(); oneriSec(i); };
      // etiket içindeki tıklama girdiyi yeniden odaklamasın
      d.onclick = ev => ev.preventDefault();
      kutu.append(d);
    });
    g.closest('.oner').append(kutu);
    oneri = { girdi: g, kutu, veri, secili: -1 };
  }, 160);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.matches('.kalem input, [data-oner]')) e.preventDefault();  // yarım form gönderilmesin
  if (!oneri || e.target !== oneri.girdi) return;
  const n = oneri.veri.length;
  if (e.key === 'ArrowDown') { e.preventDefault(); oneriIsaretle((oneri.secili + 1) % n); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); oneriIsaretle((oneri.secili - 1 + n) % n); }
  else if (e.key === 'Enter') oneriSec(Math.max(0, oneri.secili));
  else if (e.key === 'Escape') oneriKapat();
});
document.addEventListener('focusout', e => { if (oneri && e.target === oneri.girdi) oneriKapat(); });

/* ---------- teklif hesabı ---------- */
const trYaz = x => x == null ? '' : String(x).replace('.', ',');
const para = x => x.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function sayiOku(m) {  // sunucudaki sayi() ile aynı kurallar
  m = String(m).replace(/\s/g, '');
  if (m.includes(',')) m = m.replace(/\./g, '').replace(',', '.');
  else if (/^[+-]?[1-9]\d{0,2}(\.\d{3})+$/.test(m)) m = m.replace(/\./g, '');
  return m === '' ? 0 : Number(m) || 0;
}
const tForm = $('#teklif-form');
function elleYap(satir, elle) {
  $('[name=elle]', satir).value = elle ? '1' : '0';
  satir.toggleAttribute('data-elle', elle);
}
function fiyatKoy(satir) {
  const f = JSON.parse(satir.dataset.fiyatlar || '[]')[+tForm.elements.odeme.value];
  if ($('[name=elle]', satir).value === '1' || !$('[name=urun_id]', satir).value) return;
  $('[name=birim_fiyat]', satir).value = trYaz(f);
  hesapla();
}
function hesapla() {
  let ara = 0, tev = 0;
  const tevkifat = tForm.elements.tevkifat.value === '50';
  $$('.teklif-kalem', $('#kalemler')).forEach(s => {
    const al = a => sayiOku($(`[name=${a}]`, s).value);
    const t = al('adet') * al('birim_miktar') * al('birim_fiyat');
    $('output b', s).textContent = para(t);
    ara += t;
    if (tevkifat && $('[name=tevkifatli]', s).value === '1') tev += t * 0.1;
    s.toggleAttribute('data-elle', $('[name=elle]', s).value === '1');
  });
  const net = ara - sayiOku(tForm.elements.iskonto.value), kdv = net * 0.2;
  for (const [a, x] of Object.entries({ ara, kdv, tevkifat: -tev, genel: net + kdv - tev })) $(`[data-t=${a}]`).textContent = para(x);
  $('[data-tevkifat]').hidden = !tevkifat;
  $$('.tevkifat-sec').forEach(x => x.style.setProperty('display', tevkifat ? '' : 'none', tevkifat ? '' : 'important'));
}
if (tForm) {
  tForm.addEventListener('input', e => {
    if (e.target.name === 'birim_fiyat') elleYap(e.target.closest('.kalem'), true);
    hesapla();
  });
  const hepsi = () => $$('.teklif-kalem', $('#kalemler')).forEach(fiyatKoy);
  tForm.addEventListener('change', e => {
    if (e.target.name === 'odeme') { tForm.elements.kur.value = tForm.elements.kur.dataset.guncel; hepsi(); }
    hesapla();
  });
  const y = $('#fiyat-yenile');
  if (y) y.onclick = () => {
    const elle = $$('.teklif-kalem[data-elle]', $('#kalemler')).filter(s => $('[name=urun_id]', s).value);
    if (elle.length && confirm(`${elle.length} satırın fiyatı elle yazılmış. Onlar da liste fiyatına dönsün mü?`)) elle.forEach(s => elleYap(s, false));
    tForm.elements.kur.value = tForm.elements.kur.dataset.guncel;
    hepsi();
    bildir('Güncel fiyatlar getirildi. Kaydetmeyi unutmayın.', 'tamam');
  };
  hesapla();
}

/* ---------- kesim ölçüleri ---------- */
let kesimBekle;
async function kesimBak(satir) {
  const g = $('[data-kesim]', satir), b = $('.kesim-bilgi', satir), olcu = g.value;
  b.className = 'kesim-bilgi';
  if (!olcu.trim()) { b.textContent = ''; return; }
  let d;
  try { d = await (await fetch(`/api/kesim?olcu=${encodeURIComponent(olcu)}&urun=${$('[name=urun_id]', satir).value}`)).json(); } catch { return; }
  if (g.value !== olcu) return;
  if (d.hata) { b.textContent = d.hata; b.classList.add('kirmizi'); return; }
  const adet = sayiOku($('[name=adet]', satir).value);
  b.textContent = `${d.parca} parça · ${d.boy_mm} mm boydan ${d.boy} adet gerekir · artan ${d.artan} mm`;
  if (adet && adet !== d.boy) { b.textContent += ` · satırda ${trYaz(adet)} adet yazıyor`; b.classList.add('turuncu'); }
  const testere = $$('[name=asama]').find(x => /testere/i.test(x.value));
  if (testere && !testere.dataset.elle) testere.checked = true;
}
document.addEventListener('input', e => {
  if (e.target.name === 'asama') e.target.dataset.elle = '1';
  if (!e.target.matches('[data-kesim], .kalem [name=adet]')) return;
  clearTimeout(kesimBekle);
  kesimBekle = setTimeout(() => kesimBak(e.target.closest('.kalem')), 250);
});
$$('#kalemler .kalem').forEach(kesimBak);
/* liste fiyatı değişince Kaydet düğmesi görünsün */
document.addEventListener('input', e => { if (e.target.matches('[data-degisen]')) e.target.form.querySelector('button').hidden = e.target.value === e.target.defaultValue; });

/* ---------- iş emri satırları ---------- */
const kalemler = $('#kalemler');
if (kalemler) {
  $('#kalem-ekle').onclick = () => {
    kalemler.append($('#kalem-sablon').content.cloneNode(true));
    $('input', kalemler.lastElementChild).focus();
    if (tForm) hesapla();
  };
  kalemler.addEventListener('click', e => {
    if (!e.target.closest('[data-kalem-sil]')) return;
    e.target.closest('.kalem').remove();
    if (tForm) hesapla();
    if (!kalemler.children.length) $('#kalem-ekle').click();
  });
}

/* ---------- atölye ekranı ---------- */
function saatYaz() { const s = $('#saat'); if (s) s.textContent = new Date().toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' }); }
if (govde.classList.contains('ekran')) {
  saatYaz();
  setInterval(saatYaz, 5000);
  document.addEventListener('click', e => { if (e.target.closest('#tam-ekran')) document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen(); });
  // Sığmayan işler 12 saniyede bir sayfa sayfa döner
  setInterval(() => $$('[data-kaydir]').forEach(x => {
    if (x.scrollHeight - x.clientHeight < 8) return;
    const son = x.scrollTop + x.clientHeight >= x.scrollHeight - 8;
    x.scrollTo({ top: son ? 0 : x.scrollTop + x.clientHeight * 0.85, behavior: 'smooth' });
  }), 12000);
  if ('wakeLock' in navigator) {
    const uyanik = () => { if (!document.hidden) navigator.wakeLock.request('screen').catch(() => {}); };
    uyanik();
    document.addEventListener('visibilitychange', uyanik);
  }
}
