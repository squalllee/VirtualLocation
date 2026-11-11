import sys
import os

# Add the current directory to sys.path to ensure virtual_location can be imported
sys.path.append(os.getcwd())

try:
    from virtual_location.services.geocoder import resolve_location
    
    # Using specific addresses found in search results
    test_addresses = [
        "台中市北屯區東山路一段380之23號", # 全家台中大坑店
        "台中市南屯區公益路二段39號",     # 全家台中大進店
        "台中市南屯區大墩六街261號"      # 全家台中田心店
    ]
    
    print("Starting geocoding by specific address...\n")
    for addr in test_addresses:
        try:
            print(f"Address: {addr}")
            point = resolve_location(addr)
            print(f"  Coordinates: {point.latitude}, {point.longitude}")
        except Exception as e:
            print(f"  Error: {e}")
        print("-" * 30)

except ImportError as e:
    print(f"Import Error: {e}")
except Exception as e:
    print(f"An error occurred: {e}")
