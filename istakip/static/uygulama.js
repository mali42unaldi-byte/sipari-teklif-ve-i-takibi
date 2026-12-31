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
function urunKoy(satir, v) {
  const kod = $('[name=kod_giris]', satir), adet = $('[name=adet]', satir);
  if (kod) kod.value = v.kod;
  $('[name=kalem_ad]', satir).value = v.ad;
  $('[name=urun_id]', satir).value = v.id;
  $('[name=birim_miktar]', satir).value = trYaz(v.birim_miktar);
  $('[name=birim]', satir).value = v.birim;
  satir.dataset.fiyatlar = JSON.stringify(v.fiyatlar);
  olcuKur(satir, v.olcu);
  if (!adet.value) adet.value = '1';
  if (satir.matches('.teklif-kalem')) { elleYap(satir, false); fiyatKoy(satir); }
  kesimBak(satir);
  $('.stok-bilgi', satir).textContent = `${kod ? '' : v.kod + ' · '}kullanılabilir: ${v.kullanilabilir.toLocaleString('tr-TR')}`;
  adet.focus();
  adet.select();
}
function oneriSec(i) {
  const { girdi, veri } = oneri, v = veri[i];
  if (girdi.dataset.oner === 'urunler') urunKoy(girdi.closest('.kalem'), v);
  else {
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
/* Sunucudan arar; bu arada yeni bir arama başladıysa null döner */
async function oneriAra(g) {
  clearTimeout(bekleyen);
  const no = ++sira;
  try {
    const veri = await (await fetch(`/api/${g.dataset.oner}?q=${encodeURIComponent(g.value)}`)).json();
    return no === sira && document.activeElement === g && Array.isArray(veri) ? veri : null;
  } catch { return null; }
}
function oneriGoster(g, veri) {
  oneriKapat();
  if (!veri || !veri.length) return;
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
}
const oneriAc = async g => oneriGoster(g, await oneriAra(g));
document.addEventListener('input', e => {
  const g = e.target;
  if (!g.dataset.oner) return;
  if (g.dataset.oner === 'urunler') {
    const s = g.closest('.kalem');
    if ($('[name=urun_id]', s).value) {  // seçili ürün bırakıldı: onun ölçü ve fiyatı da gitsin
      for (const a of ['urun_id', 'birim_miktar', 'birim', 'birim_fiyat', 'kod_giris', 'kalem_ad', 'olcu']) { const h = $(`[name=${a}]`, s); if (h && h !== g) h.value = ''; }
      s.dataset.fiyatlar = '[]';
      olcuKur(s, { tur: '' });
    }
    $('.stok-bilgi', s).textContent = g.name === 'kalem_ad' && g.value.trim() ? 'Listeden seçilmezse stoktan düşülmez' : '';
  }
  clearTimeout(bekleyen);
  ++sira;
  if (!g.value.trim()) return oneriKapat();
  bekleyen = setTimeout(() => oneriAc(g), 160);
});
/* Boş kutuya tıklayınca Excel'deki gibi liste açılır */
document.addEventListener('click', e => { if (e.target.dataset && e.target.dataset.oner && !e.target.value && !oneri) oneriAc(e.target); });
/* Enter: yazılan kod tam tutuyorsa ya da tek ürün çıkıyorsa beklemeden seçer */
async function urunEnter(g) {
  const satir = g.closest('.kalem');
  if (!g.value.trim()) return;
  if ($('[name=urun_id]', satir).value) return $('[name=adet]', satir).focus();
  const veri = await oneriAra(g);
  if (!veri) return;
  const v = veri.find(x => x.tam) || (veri.length === 1 ? veri[0] : null);
  if (v) { oneriKapat(); return urunKoy(satir, v); }
  oneriGoster(g, veri);
  if (veri.length) oneriIsaretle(0);
  else if (g.name === 'kod_giris') $('.stok-bilgi', satir).textContent = 'Bu kodla ürün bulunamadı';
}
function sonrakiAlan(g) {
  const alanlar = $$('input:not([type=hidden]):not([type=radio]), select', g.closest('section')).filter(x => x.offsetParent);
  const s = alanlar[alanlar.indexOf(g) + 1] || $('#kalemler input');
  if (s) s.focus();
}
document.addEventListener('keydown', e => {
  const g = e.target, enter = e.key === 'Enter' && !e.isComposing;
  if (enter && g.matches('.kalem input, .kalem select, [data-oner], #teklif-form section input, #teklif-form section select')) {
    e.preventDefault();  // yarım form gönderilmesin
    if (oneri && g === oneri.girdi && oneri.secili >= 0) {
      const musteri = g.dataset.oner === 'musteriler';
      oneriSec(oneri.secili);
      if (musteri) sonrakiAlan(g);
    } else if (g.dataset.oner === 'urunler') urunEnter(g);
    else if (g.dataset.oner) { if (oneri && g === oneri.girdi) oneriSec(0); sonrakiAlan(g); }
    else if (g.closest('.kalem')) altSatir(g.closest('.kalem'));
    else if (g.id !== 'iskonto') sonrakiAlan(g);
    return;
  }
  if (!g.dataset || !g.dataset.oner) return;
  if (!oneri || g !== oneri.girdi) { if (e.key === 'ArrowDown') { e.preventDefault(); oneriAc(g); } return; }
  const n = oneri.veri.length;
  if (e.key === 'ArrowDown') { e.preventDefault(); oneriIsaretle((oneri.secili + 1) % n); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); oneriIsaretle((oneri.secili - 1 + n) % n); }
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
  const g = $('[data-kesim]', satir);
  if (!g) return;
  const b = $('.kesim-bilgi', satir), olcu = g.value;
  b.className = 'kesim-bilgi';
  if (!olcu.trim()) { b.textContent = ''; return; }
  let d;
  try { d = await (await fetch(`/api/kesim?olcu=${encodeURIComponent(olcu)}&urun=${$('[name=urun_id]', satir).value}&boy=${encodeURIComponent($('[name=olcu]', satir).value)}`)).json(); } catch { return; }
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

/* ---------- satırda değişken boy / sac ölçüsü ---------- */
function olcuKur(satir, bilgi) {
  const g = $('[name=olcu]', satir);
  if (!g) return;
  if (bilgi) { g.dataset.bilgi = JSON.stringify(bilgi); g.value = ''; }
  const b = JSON.parse(g.dataset.bilgi || '{}');
  g.readOnly = !b.tur;
  g.tabIndex = b.tur ? 0 : -1;
  g.placeholder = b.tur === 'm' ? `${trYaz(b.boy / 1000)} m` : b.tur === 'sac' ? `${b.en}x${b.boy}` : '-';
  g.title = b.tur === 'm' ? 'Boy uzunluğu (metre). Boş bırakırsanız standart boy' : b.tur === 'sac' ? 'En x boy (mm). Boş bırakırsanız standart ölçü' : '';
}
function olcuOran(metin, b) {  // sunucudaki olcu_coz ile aynı kurallar
  const m = metin.toLowerCase().replace(/mm|\s/g, '').replace(/[*×]/g, 'x').replace(/mt?$/, '');
  if (!m) return 1;
  if (b.tur === 'sac') { const p = m.match(/^(\d{2,5})x(\d{2,5})$/); return p ? p[1] * p[2] / (b.en * b.boy) : null; }
  const x = sayiOku(m), mm = Math.round(x > 100 ? x : x * 1000);
  return mm > 0 && mm <= 20000 ? mm / b.boy : null;
}
document.addEventListener('input', e => {
  if (e.target.name !== 'olcu') return;
  const satir = e.target.closest('.kalem'), b = JSON.parse(e.target.dataset.bilgi || '{}');
  const oran = b.tur ? olcuOran(e.target.value, b) : null;
  e.target.setAttribute('aria-invalid', oran === null);
  if (oran === null) return;
  $('[name=birim_miktar]', satir).value = trYaz(Math.round(b.bm * oran * 1e4) / 1e4);
  if (tForm) hesapla();
  clearTimeout(kesimBekle);
  kesimBekle = setTimeout(() => kesimBak(satir), 250);
});
$$('#kalemler .kalem').forEach(s => olcuKur(s));

/* ---------- tabloya Excel'den yapıştırma ---------- */
document.addEventListener('paste', e => {
  const g = e.target;
  if (!g.matches || !g.matches('.tablo.giris input')) return;
  const metin = e.clipboardData.getData('text').replace(/\r/g, '').replace(/\n+$/, '');
  if (!/[\n\t]/.test(metin)) return;
  e.preventDefault();
  const hucreler = tr => $$('input:not([type=hidden])', tr);
  let tr = g.closest('tr'), n = 0;
  const bas = hucreler(tr).indexOf(g);
  for (const satir of metin.split('\n')) {
    if (!tr) break;
    satir.split('\t').forEach((x, i) => { const h = hucreler(tr)[bas + i]; if (h) { h.value = x.trim(); n++; } });
    tr = tr.nextElementSibling;
  }
  bildir(`${n} hücre yapıştırıldı. Kaydetmeyi unutmayın.`, 'tamam');
});

/* ---------- ürün kartında sac kilosu ---------- */
const urunForm = $('[data-ozgul]') && $('[data-ozgul]').closest('form');
if (urunForm) {
  const el = urunForm.elements, grupBak = () => {
    const sac = el.grup.value === 'sac' || !el.grup.value && /^SAC/i.test(el.kod.value);
    $$('[data-sac]', urunForm).forEach(x => { x.hidden = !sac; });
    return sac;
  };
  urunForm.addEventListener('input', e => {
    const sac = grupBak(), al = a => sayiOku(el[a].value);
    if (sac && ['en', 'boy', 'kalinlik'].includes(e.target.name) && al('en') && al('boy') && al('kalinlik')) {
      el.birim_miktar.value = trYaz(Math.round(al('en') * al('boy') * al('kalinlik') * $('[data-ozgul]').dataset.ozgul / 1e4) / 100);
      el.birim.value = 'kg';
    } else if (e.target.name === 'boy' && el.birim.value === 'm' && al('boy')) el.birim_miktar.value = trYaz(al('boy') / 1000);
  });
  grupBak();
}
/* liste fiyatı değişince Kaydet düğmesi görünsün */
document.addEventListener('input', e => { if (e.target.matches('[data-degisen]')) e.target.form.querySelector('button').hidden = e.target.value === e.target.defaultValue; });

/* ---------- iş emri satırları ---------- */
const kalemler = $('#kalemler');
function altSatir(satir) {
  if (satir.nextElementSibling) $('input', satir.nextElementSibling).focus();
  else $('#kalem-ekle').click();
}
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

const takimEkle = $('#takim-ekle');
if (takimEkle) {
  const sec = $('select', takimEkle), kac = $('[data-takim-adet]', takimEkle);
  kac.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); $('button', takimEkle).click(); } };
  $('button', takimEkle).onclick = async () => {
    const n = sayiOku(kac.value);
    if (!sec.value) { sec.focus(); return; }
    if (!(n > 0)) { bildir('Takım sayısı sıfırdan büyük olmalı.', 'hata'); kac.focus(); return; }
    let parcalar;
    try { parcalar = await (await fetch(`/api/takim/${sec.value}`)).json(); } catch { return bildir('Takım alınamadı, yeniden deneyin.', 'hata'); }
    for (const p of parcalar) {
      let satir = kalemler.lastElementChild;
      if (!satir || $$('input', satir).some(x => ['urun_id', 'kalem_ad', 'kod_giris'].includes(x.name) && x.value)) {
        kalemler.append($('#kalem-sablon').content.cloneNode(true));
        satir = kalemler.lastElementChild;
      }
      $('[name=adet]', satir).value = trYaz(Math.round(p.adet * n * 1e4) / 1e4);
      urunKoy(satir, p);
    }
    if (tForm) hesapla();
    bildir(`${parcalar.length} parça eklendi`, 'tamam');
    sec.value = ''; kac.value = '1';
  };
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
