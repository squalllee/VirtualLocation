import sys
import os

# Add the current directory to sys.path to ensure virtual_location can be imported
sys.path.append(os.getcwd())

try:
    from virtual_location.services.geocoder import resolve_candidates, GeocodeError
    from virtual_location.core.models import GeoPoint
    
    # Include "台中市" to help Nominatim narrow down the area
    test_queries = [
        "全家便利商店 台中市市民店",
        "全家便利商店 台中市成功店",
        "全家便利商店 台中市大坑店"
    ]
    
    print("Starting geocoding test...\n")
    for query in test_queries:
        try:
            print(f"Querying: {query}")
            candidates = resolve_candidates(query, limit=3)
            if not candidates:
                print("  No candidates found.")
            for c in candidates:
                print(f"  Found: {c.display_name}")
                print(f"  Coordinates: {c.point.latitude}, {c.point.longitude}")
        except GeocodeError as e:
            print(f"  Error: {e}")
        except Exception as e:
            print(f"  Unexpected Error: {type(e).__name__}: {e}")
        print("-" * 30)

except ImportError as e:
    print(f"Import Error: {e}")
except Exception as e:
    print(f"An error occurred: {e}")
