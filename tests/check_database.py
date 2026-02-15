"""
Sprawdź zawartość bazy danych Supabase
"""
from database import SupabaseManager
from config import settings

def main():
    db = SupabaseManager()
    
    print("=" * 80)
    print("SPRAWDZENIE BAZY DANYCH SUPABASE")
    print("=" * 80)
    print(f"URL: {settings.SUPABASE_URL}")
    print()
    
    # Health check
    if db.health_check():
        print("✅ Połączenie z bazą OK")
    else:
        print("❌ Brak połączenia z bazą")
        return
    
    print("\n" + "=" * 80)
    print("TABELA: rsi_l3_trades (SYGNAŁY TRADINGOWE)")
    print("=" * 80)
    
    # Pobierz ostatnie 10 sygnałów
    try:
        response = db.client.table("rsi_l3_trades").select("*").order("created_at", desc=True).limit(10).execute()
        trades = response.data
        
        if trades:
            print(f"✅ Znaleziono {len(trades)} sygnałów:")
            for i, trade in enumerate(trades, 1):
                print(f"\n{i}. {trade.get('pair')} - {trade.get('direction')} @ ${trade.get('entry_price')}")
                print(f"   Timestamp: {trade.get('timestamp')}")
                print(f"   RSI: {trade.get('rsi_value')}")
                print(f"   L3 Score: {trade.get('l3_score_total')}/{trade.get('l3_score_max')}")
                print(f"   Reasons: {', '.join(trade.get('signal_reasons', []))}")
        else:
            print("⚠️  BRAK SYGNAŁÓW W BAZIE DANYCH")
            print("   Bot działa, ale nie wygenerował jeszcze żadnych sygnałów.")
            print("   Możliwe przyczyny:")
            print("   - RSI nie jest w strefie oversold/overbought")
            print("   - Imbalance nie przekracza progu 0.4")
            print("   - L3 score < 5 punktów")
            print("   - Volume ratio < 1.0")
    except Exception as e:
        print(f"❌ Błąd pobierania sygnałów: {e}")
    
    print("\n" + "=" * 80)
    print("TABELA: rsi_l3_orderbook_snapshots (SNAPSHOTY ORDERBOOKA)")
    print("=" * 80)
    
    try:
        response = db.client.table("rsi_l3_orderbook_snapshots").select("*").order("timestamp", desc=True).limit(5).execute()
        snapshots = response.data
        
        if snapshots:
            print(f"✅ Znaleziono {len(snapshots)} ostatnich snapshotów:")
            for i, snap in enumerate(snapshots, 1):
                print(f"\n{i}. {snap.get('pair')} @ {snap.get('timestamp')}")
                print(f"   Mid Price: ${snap.get('mid_price')}")
                print(f"   Imbalance: {snap.get('imbalance_ratio')}")
                print(f"   Spread: ${snap.get('spread')}")
        else:
            print("⚠️  BRAK SNAPSHOTÓW")
    except Exception as e:
        print(f"❌ Błąd pobierania snapshotów: {e}")
    
    print("\n" + "=" * 80)
    print("STATYSTYKI")
    print("=" * 80)
    
    try:
        # Zlicz sygnały per pair
        response = db.client.table("rsi_l3_trades").select("pair", count="exact").execute()
        print(f"Łącznie sygnałów: {response.count}")
        
        # Zlicz snapshoty
        response = db.client.table("rsi_l3_orderbook_snapshots").select("id", count="exact").execute()
        print(f"Łącznie snapshotów orderbooka: {response.count}")
    except Exception as e:
        print(f"❌ Błąd statystyk: {e}")
    
    print("\n" + "=" * 80)

if __name__ == "__main__":
    main()
