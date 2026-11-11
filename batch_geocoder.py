import csv
import sys
import os
import time

# Ensure we can import virtual_location
sys.path.append(os.getcwd())

from virtual_location.services.geocoder import resolve_location, GeocodeError

def batch_geocode(input_file, output_file):
    if not os.path.exists(input_file):
        print(f"Error: {input_file} not found.")
        return

    with open(input_file, "r", encoding="utf-8") as f:
        addresses = [line.strip() for line in f if line.strip()]

    print(f"Starting batch geocoding for {len(addresses)} addresses...")
    
    file_exists = os.path.exists(output_file)
    
    # Track successful addresses to avoid re-processing them
    successful_addresses = set()
    if file_exists:
        with open(output_file, "r", encoding="utf-8") as f_check:
            reader = csv.DictReader(f_check)
            for row in reader:
                if row.get("status") == "success":
                    successful_addresses.add(row["address"])
        print(f"Resuming: {len(successful_addresses)} successful addresses already processed.")

    # We use 'a' to append new results. 
    # Note: If we are retrying failed ones, they will be appended to the file.
    with open(output_file, "a", encoding="utf-8", newline="") as f:
        fieldnames = ["address", "latitude", "longitude", "status"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        
        if not file_exists:
            writer.writeheader()

        for i, addr in enumerate(addresses):
            if addr in successful_addresses:
                continue

            print(f"[{i+1}/{len(addresses)}] Geocoding: {addr}")
            try:
                point = resolve_location(addr)
                result = {
                    "address": addr,
                    "latitude": point.latitude,
                    "longitude": point.longitude,
                    "status": "success"
                }
            except GeocodeError as e:
                print(f"  Geocode error: {e}")
                result = {
                    "address": addr,
                    "latitude": None,
                    "longitude": None,
                    "status": f"error: {e}"
                }
            except Exception as e:
                print(f"  Unexpected error: {e}")
                result = {
                    "address": addr,
                    "latitude": None,
                    "longitude": None,
                    "status": f"unexpected error: {e}"
                }
            
            writer.writerow(result)
            f.flush() 
            
            # Respect Nominatim's usage policy (max 1 request per second)
            time.sleep(1.1)

    print(f"Done! Results saved to {output_file}")
    
    # Print summary by reading the file and deduplicating (taking the latest entry for each address)
    print("Final Summary:")
    with open(output_file, "r", encoding="utf-8") as f_summary:
        reader = csv.DictReader(f_summary)
        # Use a dict to keep only the last entry for each address
        latest_results = {}
        for row in reader:
            latest_results[row["address"]] = row
        
        total_processed = len(latest_results)
        success_count = sum(1 for r in latest_results.values() if r["status"] == "success")
        print(f"Total unique addresses in file: {total_processed}")
        print(f"Successful: {success_count}")
        print(f"Failed: {total_processed - success_count}")

if __name__ == "__main__":
    input_f = "stores_list.txt"
    output_f = "taichung_stores_coords.csv"
    batch_geocode(input_f, output_f)
