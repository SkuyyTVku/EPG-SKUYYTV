import requests
import lxml.etree as ET
import json
import re
import gzip
import shutil

# ==========================================================
# 1. LOAD CONFIGURATION
# ==========================================================
try:
    with open("config.json", encoding="utf-8") as f:
        config = json.load(f)
except FileNotFoundError:
    print("Error: config.json tidak ditemukan!")
    exit(1)

output_file = config.get("output", "skuyyepgtvku.xml")
root = ET.Element("tv", attrib={"generator-info-name": "SKUYYTV-EPG"})

processed_channels = set()
processed_programmes = set()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# ==========================================================
# 2. KONVERSI BERSIH KE AKHIRAN .SKUYY SAJA
# ==========================================================
def clean_to_skuyy(original_id):
    """
    Membersihkan angka acak, tag kualitas, dan semua akhiran negara/domain
    (.id, .my, .sg, .ind, .in, .uk, .us, .fr, .nl, dll) menjadi format tunggal .SKUYY
    """
    if not original_id:
        return ""

    clean = original_id.lower().strip()

    # 1. Hapus angka acak di awal ID (Contoh: '28rtv.id' -> 'rtv.id')
    clean = re.sub(r'^\d+(?=[a-z])', '', clean)

    # 2. Hapus tag kualitas dalam kurung
    for tag in [".(hd)", "(hd)", ".(sd)", "(sd)", ".(fhd)", "(fhd)", ".(uhd)", "(uhd)"]:
        clean = clean.replace(tag, "")

    # 3. Khusus beIN Sports: gabung kode region agar jadwal ID/MY/FR tidak tertimpa
    if "beinsport" in clean:
        clean = clean.replace(".id", "id").replace(".my", "my").replace(".fr", "fr")

    # 4. Whitelist channel yang memang memiliki akhiran 'tv' pada nama aslinya
    special_channels = [
        "sctv", "trans7", "transtv", "atv", "antv", "tvone",
        "daaitv", "gtv", "jtv", "jaktv", "mdtv", "mnctv",
        "rajawalitv", "tvri", "btv", "garudatv", "inewstv",
        "jawapostv", "kompastv", "metrotv", "sinpotv", "rtv", "8tv",
        "mentaritv", "hgtv", "warnertv", "vtv"
    ]
    is_special = any(sp in clean for sp in special_channels)

    # 5. Hapus semua akhiran negara/domain/kualitas (.id, .my, .sg, .ind, .india, .in, .uk, .us, .fr, .nl, .com, _in, -uk, .4k, dll)
    for _ in range(3):
        clean = re.sub(r'[\._-]([a-z]{2,6}|4k)$', '', clean)

    # 6. Fix duplikasi kata 'id' atau 'tv' di ujung nama channel non-whitelist (Contoh: 'warnertvid' -> 'warnertv', 'hboid' -> 'hbo')
    if not is_special and "beinsport" not in clean:
        clean = re.sub(r'(id|tv)$', '', clean)
    else:
        clean = re.sub(r'tvid$', 'tv', clean)

    # 7. Bersihkan karakter non-alfanumerik & titik di tengah nama
    clean = re.sub(r'[^a-z0-9_]+', '', clean).strip('_')

    return f"{clean}.SKUYY"

def fetch_xml_content(url):
    r = requests.get(url, headers=HEADERS, timeout=90)
    r.raise_for_status()
    content = r.content
    if content[:2] == b'\x1f\x8b':
        content = gzip.decompress(content)
    return content

# ==========================================================
# 3. PROSES DATA EPG (TUNGGAL .SKUYY, TANPA DUPLIKAT)
# ==========================================================
for source in config.get("sources", []):
    try:
        src_name = source.get("name", "Unknown")
        src_url = source.get("url", "")
        channel_filter = source.get("channels")

        filter_map = None
        if isinstance(channel_filter, dict) and len(channel_filter) > 0:
            filter_map = {k.strip().lower(): v.strip() for k, v in channel_filter.items()}

        print(f"[*] Processing Source: {src_name}...")
        raw_xml = fetch_xml_content(src_url)

        parser = ET.XMLParser(recover=True, encoding='utf-8')
        xml_data = ET.fromstring(raw_xml, parser=parser)

        for elem in xml_data:
            # --- PROSES TAG CHANNEL ---
            if elem.tag == "channel":
                raw_id = elem.get("id")
                if not raw_id:
                    continue

                raw_id_lower = raw_id.strip().lower()
                if filter_map is not None and raw_id_lower not in filter_map:
                    continue

                custom_target = filter_map.get(raw_id_lower, "") if filter_map else ""
                skuyy_id = custom_target if custom_target else clean_to_skuyy(raw_id)

                if skuyy_id and skuyy_id not in processed_channels:
                    elem.set("id", skuyy_id)
                    root.append(elem)
                    processed_channels.add(skuyy_id)

            # --- PROSES TAG PROGRAMME ---
            elif elem.tag == "programme":
                raw_channel = elem.get("channel")
                start_time = elem.get("start")
                if not raw_channel or not start_time:
                    continue

                raw_chan_lower = raw_channel.strip().lower()
                if filter_map is not None and raw_chan_lower not in filter_map:
                    continue

                custom_target = filter_map.get(raw_chan_lower, "") if filter_map else ""
                skuyy_channel = custom_target if custom_target else clean_to_skuyy(raw_channel)
                if not skuyy_channel:
                    continue

                # Proses judul & branding
                for title in elem.findall("title"):
                    if title.text:
                        text = title.text.strip()
                        text = re.sub(r"[\u0E00-\u0E7F]+", "", text)
                        text = re.sub(r"[^\x00-\x7F]+", "", text)
                        text = re.sub(r"\s{2,}", " ", text).strip()
                        if not text:
                            text = "Premium Content"
                        text = re.sub(r"\([^)]*\)$", "", text).strip()
                        title.text = f"{text} (SKUYY TV)"

                # Filtering Kategori
                categories = elem.findall("category")
                if "beinsport" in skuyy_channel.lower():
                    for cat in categories:
                        elem.remove(cat)
                    new_cat = ET.SubElement(elem, "category")
                    new_cat.text = "Sports"
                else:
                    for cat in categories:
                        if cat.text:
                            cat.text = re.sub(r"[^\x00-\x7F]+", "", cat.text).strip()

                prog_title = elem.find("title").text if elem.find("title") is not None else ""

                skuyy_prog_key = f"{skuyy_channel}_{start_time}_{prog_title}"
                if skuyy_prog_key not in processed_programmes:
                    elem.set("channel", skuyy_channel)
                    root.append(elem)
                    processed_programmes.add(skuyy_prog_key)

    except Exception as e:
        print(f"[!] Error pada {source.get('name', 'Unknown')}: {e}")

# ==========================================================
# 4. EXPORT FILE (XML & GZIP)
# ==========================================================
print(f"\n[+] Saving final XML to {output_file}...")
tree = ET.ElementTree(root)
tree.write(output_file, encoding="utf-8", xml_declaration=True, pretty_print=True)

with open(output_file, "rb") as f_in, gzip.open(f"{output_file}.gz", "wb") as f_out:
    shutil.copyfileobj(f_in, f_out)

print("✅ BERHASIL SINKRON UNTUK SKUYY TV!")
print(f"[*] Total Channel Unik (.SKUYY): {len(processed_channels)}")
print(f"[*] Total Jadwal Acara Terproses: {len(processed_programmes)}")
