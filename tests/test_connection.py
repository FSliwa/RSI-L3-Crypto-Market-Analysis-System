"""
Test połączenia WebSocket z Binance
"""
import asyncio
import websockets
import json
from datetime import datetime

async def test_single_stream():
    """Test pojedynczego streamu"""
    pair = "btcusdt"
    stream = f"{pair}@kline_1m"
    ws_url = f"wss://fstream.binance.com/stream?streams={stream}"
    
    print(f"🔌 Testing connection to: {ws_url}")
    print(f"⏰ Time: {datetime.now()}")
    
    try:
        async with websockets.connect(
            ws_url,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=10,
            max_size=10**7,
            compression=None
        ) as ws:
            print("✅ Connected successfully!")
            
            # Poczekaj na 3 wiadomości
            for i in range(3):
                message = await asyncio.wait_for(ws.recv(), timeout=30)
                data = json.loads(message)
                print(f"📨 Message {i+1} received")
                if 'data' in data and 'k' in data['data']:
                    kline = data['data']['k']
                    print(f"   Symbol: {kline['s']}, Close: {kline['c']}, Time: {kline['t']}")
            
            print("✅ Test passed!")
            
    except asyncio.TimeoutError:
        print("❌ Timeout during connection or receiving data")
    except Exception as e:
        print(f"❌ Error: {type(e).__name__}: {e}")

async def test_multiple_streams():
    """Test wielu streamów jednocześnie"""
    pairs = ["btcusdt", "ethusdt"]
    
    print(f"\n🔌 Testing multiple streams...")
    
    async def test_pair(pair):
        stream = f"{pair}@kline_1m"
        ws_url = f"wss://fstream.binance.com/stream?streams={stream}"
        
        try:
            async with websockets.connect(
                ws_url,
                ping_interval=20,
                ping_timeout=10,
                close_timeout=10,
                max_size=10**7,
                compression=None
            ) as ws:
                print(f"✅ {pair.upper()} connected")
                message = await asyncio.wait_for(ws.recv(), timeout=30)
                data = json.loads(message)
                print(f"📨 {pair.upper()} received first message")
                return True
        except Exception as e:
            print(f"❌ {pair.upper()} failed: {e}")
            return False
    
    # Test równolegle
    results = await asyncio.gather(*[test_pair(p) for p in pairs], return_exceptions=True)
    
    success = sum(1 for r in results if r is True)
    print(f"\n✅ Success: {success}/{len(pairs)}")

async def test_with_delays():
    """Test z opóźnieniami między połączeniami"""
    pairs = ["btcusdt", "ethusdt"]
    
    print(f"\n🔌 Testing with delays...")
    
    for pair in pairs:
        stream = f"{pair}@kline_1m"
        ws_url = f"wss://fstream.binance.com/stream?streams={stream}"
        
        print(f"🔌 Connecting to {pair.upper()}...")
        
        try:
            async with websockets.connect(
                ws_url,
                ping_interval=20,
                ping_timeout=10,
                close_timeout=10,
                max_size=10**7,
                compression=None
            ) as ws:
                print(f"✅ {pair.upper()} connected")
                message = await asyncio.wait_for(ws.recv(), timeout=30)
                print(f"📨 {pair.upper()} received data")
        except Exception as e:
            print(f"❌ {pair.upper()} failed: {e}")
        
        # Opóźnienie przed następnym
        if pair != pairs[-1]:
            print(f"⏳ Waiting 2 seconds...")
            await asyncio.sleep(2)

if __name__ == "__main__":
    print("=" * 80)
    print("BINANCE WEBSOCKET CONNECTION TEST")
    print("=" * 80)
    
    # Test 1: Pojedynczy stream
    print("\n=== TEST 1: Single Stream ===")
    asyncio.run(test_single_stream())
    
    # Test 2: Wiele streamów równolegle
    print("\n=== TEST 2: Multiple Streams (Parallel) ===")
    asyncio.run(test_multiple_streams())
    
    # Test 3: Wiele streamów z opóźnieniami
    print("\n=== TEST 3: Multiple Streams (With Delays) ===")
    asyncio.run(test_with_delays())
    
    print("\n" + "=" * 80)
    print("Test completed!")
    print("=" * 80)
