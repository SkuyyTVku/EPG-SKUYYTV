import requests
import lxml.etree as ET
import json
import re
import gzip
import shutil
import copy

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
# 2. LOGIKA PERBAIKAN & PEMBERSIHAN ID
# ==========================================================
def fix_default_id(original_id):
    if not original_id:
        return ""
    clean = original_id.strip()

    # 1. Hapus angka acak di awal ID
    clean = re.sub(r'^\d+(?=[a-zA-Z])', '', clean)

    # 2. Rapikan format .(HD). atau .(SD).
    if "(HD)" in clean or "(SD)" in clean:
        match_domain = re.search(r'\.[a-z0-9]{2,4}$', clean, re.IGNORECASE)
        domain = match_domain.group(0) if match_domain else ""
        base_name = clean[:-len(domain)] if domain else clean
        base_name = base_name.replace(".", "")
        base_name = re.sub(r'\(HD\)', '.(HD)', base_name)
        base_name = re.sub(r'\(SD\)', '.(SD)', base_name)
        clean = f"{base_name}{domain}"

    # 3. Fix duplikasi kata domain
    clean = re.sub(r'id(\.id)$', r'\1', clean, flags=re.IGNORECASE)
    clean = re.sub(r'my(\.my)$', r'\1', clean, flags=re.IGNORECASE)
    clean = re.sub(r'sg(\.sg)$', r'\1', clean, flags=re.IGNORECASE)

    return clean

def clean_to_skuyy(fixed_id):
    if not fixed_id:
        return ""
    clean = fixed_id.lower().strip()
    clean = clean.replace(".(hd)", "").replace("(hd)", "").replace(".(sd)", "").replace("(sd)", "")

    if "beinsport" in clean:
        clean = clean.replace(".id", "id").replace(".my", "my").replace(".fr", "fr")

    special_channels = [
        "sctv", "trans7", "transtv", "atv", "antv", "tvone",
        "daaitv", "gtv", "jtv", "jaktv", "mdtv", "mnctv",
        "rajawalitv", "tvri", "btv", "garudatv", "inewstv",
        "jawapostv", "kompastv", "metrotv", "sinpotv", "rtv", "8tv",
        "mentaritv", "hgtv", "warnertv", "vtv"
    ]
    is_special = any(sp in clean for sp in special_channels)

    for _ in range(3):
        clean = re.sub(r'\.[a-z0-9]{2,4}$', '', clean)

    if not is_special and "beinsport" not in clean:
        clean = re.sub(r'(id|tv)$', '', clean)

    clean = re.sub(r'[^a-z0-9]+$', '', clean)
    return f"{clean}.SKUYY"

def fetch_xml_content(url):
    r = requests.get(url, headers=HEADERS, timeout=90)
    r.raise_for_status()
    content = r.content
    # Deteksi otomatis jika file berbentuk GZIP (.xml.gz)
    if content[:2] == b'\x1f\x8b':
        content = gzip.decompress(content)
    return content

# ==========================================================
# 3. PROSES DATA EPG
# ==========================================================
for source in config.get("sources", []):
    try:
        src_name = source.get("name", "Unknown")
        src_url = source.get("url", "")
        channel_filter = source.get("channels")  # None jika ambil semua, dict jika difilter

        # Buat lookup lowercase agar pencocokan ID tidak sensitif huruf besar/kecil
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

                # Lewati jika source memakai filter dan ID tidak ada di daftar
                if filter_map is not None and raw_id_lower not in filter_map:
                    continue

                default_id = fix_default_id(raw_id)
                custom_target = filter_map.get(raw_id_lower, "") if filter_map else ""
                skuyy_id = custom_target if custom_target else clean_to_skuyy(default_id)

                # 1. Simpan Versi Default (hanya jika tidak pakai custom rename khusus, atau tetap simpan keduanya)
                if default_id not in processed_channels:
                    new_chan_def = copy.deepcopy(elem)
                    new_chan_def.set("id", default_id)
                    root.append(new_chan_def)
                    processed_channels.add(default_id)

                # 2. Simpan Versi .SKUYY / Custom ID
                if skuyy_id not in processed_channels:
                    new_chan_skuyy = copy.deepcopy(elem)
                    new_chan_skuyy.set("id", skuyy_id)
                    root.append(new_chan_skuyy)
                    processed_channels.add(skuyy_id)

            # --- PROSES TAG PROGRAMME ---
            elif elem.tag == "programme":
                raw_channel = elem.get("channel")
                start_time = elem.get("start")
                if not raw_channel or not start_time:
                    continue

                raw_chan_lower = raw_channel.strip().lower()

                # Lewati jika source memakai filter dan channel tidak ada di daftar
                if filter_map is not None and raw_chan_lower not in filter_map:
                    continue

                default_channel = fix_default_id(raw_channel)
                custom_target = filter_map.get(raw_chan_lower, "") if filter_map else ""
                skuyy_channel = custom_target if custom_target else clean_to_skuyy(default_channel)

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
                if "beinsport" in default_channel.lower():
                    for cat in categories:
                        elem.remove(cat)
                    new_cat = ET.SubElement(elem, "category")
                    new_cat.text = "Sports"
                else:
                    for cat in categories:
                        if cat.text:
                            cat.text = re.sub(r"[^\x00-\x7F]+", "", cat.text).strip()

                prog_title = elem.find("title").text if elem.find("title") is not None else ""

                # 1. Simpan Program untuk ID Default
                default_prog_key = f"{default_channel}_{start_time}_{prog_title}"
                if default_prog_key not in processed_programmes:
                    new_prog_def = copy.deepcopy(elem)
                    new_prog_def.set("channel", default_channel)
                    root.append(new_prog_def)
                    processed_programmes.add(default_prog_key)

                # 2. Simpan Program untuk ID .SKUYY / Custom ID
                skuyy_prog_key = f"{skuyy_channel}_{start_time}_{prog_title}"
                if skuyy_prog_key not in processed_programmes:
                    new_prog_skuyy = copy.deepcopy(elem)
                    new_prog_skuyy.set("channel", skuyy_channel)
                    root.append(new_prog_skuyy)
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
print(f"[*] Total ID Terproses (Rapi & SKUYY): {len(processed_channels)}")
print(f"[*] Total Jadwal Acara Terproses: {len(processed_programmes)}")
