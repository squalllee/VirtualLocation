import requests
import re
import time

def scrape_taichung_family_mart():
    base_url = "https://twcoupon.com/"
    city_url = "https://twcoupon.com/brandshopcity-%E5%85%A8%E5%AE%B6%E4%BE%BF%E5%88%A9%E5%95%86%E5%BA%97-%E5%8F%B0%E4%B8%AD%E5%B8%82-%E9%9B%BB%E8%A9%B1-%E5%9C%B0%E5%9D%80.html"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }

    print(f"Fetching city page: {city_url}")
    response = requests.get(city_url, headers=headers)
    response.raise_for_status()
    html = response.text

    # Extract district links
    # The links look like: <a href="brandshoparea-全家便利商店-台中市西區-電話-地址.html">台中市西區</a>
    # Or encoded: brandshoparea-%e5%85%a8%e5%ae%b6%e4%be%bf%e5%88%a9%e5%95%86%e5%ba%97-%e5%8f%b0%e4%b8%ad%e5%b8%82-%e8%a5%bf%e5%8d%80-%e9%9b%bb%e8%a9%b1-%e5%9c%b0%e5%9d%80.html
    # Based on previous execute, they are in href="..."
    
    links = re.findall(r'href="(brandshoparea-[^"]*)"', html)
    # We want only Taichung links. The city page should only have Taichung links, 
    # but let's be safe and filter if needed.
    # The user said 29 district-specific links were extracted.
    
    district_urls = [base_url + link for link in links if "brandshoparea" in link]
    print(f"Found {len(district_urls)} district links.")

    all_addresses = []
    address_regex = re.compile(r'<em>地址：</em>([^<]+)')

    for i, url in enumerate(district_urls):
        print(f"[{i+1}/{len(district_urls)}] Scraping: {url}")
        try:
            res = requests.get(url, headers=headers, timeout=15)
            res.raise_for_status()
            content = res.text
            
            matches = address_regex.findall(content)
            for addr in matches:
                addr = addr.strip()
                if addr:
                    all_addresses.append(addr)
            
            # Be polite to the server
            time.sleep(1)
        except Exception as e:
            print(f"Error scraping {url}: {e}")

    print(f"Total addresses found: {len(all_addresses)}")
    
    with open("stores_list.txt", "w", encoding="utf-8") as f:
        for addr in all_addresses:
            f.write(addr + "\n")
    
    print("Addresses saved to stores_list.txt")

if __name__ == "__main__":
    scrape_taichung_family_mart()
