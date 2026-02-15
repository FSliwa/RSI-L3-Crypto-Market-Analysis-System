/**
 * Flash Trade Node.js Bridge v3
 * Updated for flash-sdk 11.x with correct constructor signature
 */

// Use flash-sdk internal dependencies to avoid version conflicts
const { PerpetualsClient, PoolConfig, Side, Privilege, sendTransactionV3, confirmTransactionV3 } = require("flash-sdk");
const { Connection, Keypair, PublicKey, VersionedTransaction } = require("flash-sdk/node_modules/@solana/web3.js");
const anchor = require("flash-sdk/node_modules/@coral-xyz/anchor");
const bs58 = require("bs58");
const BN = require("bn.js");

const RPC_URL = process.env.RPC_URL || "https://api.mainnet-beta.solana.com";

class FlashBridgeV3 {
    constructor(privateKeyBase58 = null) {
        this.privateKeyBase58 = privateKeyBase58;
        this.wallet = null;
        this.poolConfig = null;
        this.client = null;
        this.provider = null;
    }

    _ensureWallet() {
        if (!this.wallet && this.privateKeyBase58) {
            const decode = bs58.decode || bs58.default?.decode;
            const secretKey = decode(this.privateKeyBase58);
            const keypair = Keypair.fromSecretKey(secretKey);
            this.wallet = new anchor.Wallet(keypair);
        }
        return this.wallet;
    }

    _ensurePoolConfig() {
        if (!this.poolConfig) {
            this.poolConfig = PoolConfig.fromIdsByName("Crypto.1", "mainnet-beta");
        }
        return this.poolConfig;
    }

    _ensureProvider() {
        if (!this.provider) {
            this._ensureWallet();
            const conn = new Connection(RPC_URL, { commitment: "confirmed" });
            this.provider = new anchor.AnchorProvider(conn, this.wallet, { commitment: "confirmed" });
            anchor.setProvider(this.provider);
        }
        return this.provider;
    }

    async _ensureClient() {
        if (!this.client) {
            const provider = this._ensureProvider();
            const poolConfig = this._ensurePoolConfig();
            
            this.client = new PerpetualsClient(
                provider,
                poolConfig.programId,
                poolConfig.perpComposibilityProgramId,
                poolConfig.fbNftRewardProgramId,
                null,
                { commitment: "confirmed" },
                false
            );
            
            await this.client.loadAddressLookupTable(poolConfig);
        }
        return this.client;
    }

    async getBalance() {
        try {
            const provider = this._ensureProvider();
            const balance = await provider.connection.getBalance(this.wallet.publicKey);
            return {
                success: true,
                balance: balance / 1e9,
                pubkey: this.wallet.publicKey.toString()
            };
        } catch (error) {
            return { success: false, error: error.message };
        }
    }

    async getPoolInfo() {
        try {
            const poolConfig = this._ensurePoolConfig();
            return {
                success: true,
                poolName: poolConfig.poolName,
                poolAddress: poolConfig.poolAddress.toString(),
                custodies: poolConfig.custodies.map(c => ({
                    symbol: c.symbol,
                    mintKey: c.mintKey.toString()
                }))
            };
        } catch (error) {
            return { success: false, error: error.message };
        }
    }

    async getPosition(symbol) {
        try {
            await this._ensureClient();
            const poolConfig = this._ensurePoolConfig();
            
            const custody = poolConfig.custodies.find(c => c.symbol === symbol);
            if (!custody) {
                return { success: false, error: "Custody not found for " + symbol };
            }
            
            const usdcCustody = poolConfig.custodies.find(c => c.symbol === "USDC");
            
            // Check for positions using getPositionKey
            try {
                // LONG position (collateral = target token)
                const longPosKey = this.client.getPositionKey(
                    this.wallet.publicKey,
                    custody.custodyAccount,
                    custody.custodyAccount,
                    Side.Long
                );
                const longAcct = await this.provider.connection.getAccountInfo(longPosKey);
                if (longAcct) {
                    return {
                        success: true,
                        position: { symbol, side: "long", exists: true }
                    };
                }
            } catch (e) {}
            
            // Check SHORT (collateral = USDC)
            try {
                const shortPosKey = this.client.getPositionKey(
                    this.wallet.publicKey,
                    custody.custodyAccount,
                    usdcCustody.custodyAccount,
                    Side.Short
                );
                const shortAcct = await this.provider.connection.getAccountInfo(shortPosKey);
                if (shortAcct) {
                    return {
                        success: true,
                        position: { symbol, side: "short", exists: true }
                    };
                }
            } catch (e) {}

            return { success: true, position: null };
        } catch (error) {
            return { success: false, error: error.message };
        }
    }

    async openPosition(symbol, side, collateralUsd, leverage) {
        try {
            const client = await this._ensureClient();
            const poolConfig = this._ensurePoolConfig();
            
            const sideEnum = side.toLowerCase() === "long" ? Side.Long : Side.Short;
            const collateralSymbol = sideEnum === Side.Long ? symbol : "USDC";
            
            const sizeUsd = collateralUsd * leverage;
            
            // Price with 3% slippage tolerance (0 = no limit)
            const priceWithSlippage = new BN(0);
            
            // Collateral and size in 6 decimals (USD_DECIMALS)
            const collateralWithFee = new BN(Math.floor(collateralUsd * 1e6));
            const size = new BN(Math.floor(sizeUsd * 1e6));
            
            console.error("Opening position:", {
                targetSymbol: symbol,
                collateralSymbol,
                side: side.toLowerCase(),
                collateralUsd,
                leverage,
                sizeUsd
            });
            
            const txResult = await client.openPosition(
                symbol,
                collateralSymbol,
                priceWithSlippage,
                collateralWithFee,
                size,
                sideEnum,
                poolConfig,
                Privilege.None
            );
            
            // Send transaction
            const signature = await sendTransactionV3(
                this.provider.connection,
                txResult.instructions,
                this.wallet.payer,
                {
                    addressLookupTableAccounts: txResult.addressLookupTableAccounts || [],
                    preInstructions: txResult.preInstructions || [],
                    postInstructions: txResult.postInstructions || [],
                    additionalSigners: txResult.additionalSigners || [],
                    prioritizationFee: 50000,
                    skipPreflight: true
                }
            );
            
            await confirmTransactionV3(this.provider.connection, signature, "confirmed", 60000);

            return {
                success: true,
                signature: signature,
                position: {
                    symbol,
                    side: side.toLowerCase(),
                    collateral: collateralUsd,
                    leverage,
                    sizeUsd
                }
            };
        } catch (error) {
            console.error("Open position error:", error.message);
            return { success: false, error: error.message };
        }
    }

    async closePosition(symbol, side) {
        try {
            const client = await this._ensureClient();
            const poolConfig = this._ensurePoolConfig();
            
            const sideEnum = side.toLowerCase() === "long" ? Side.Long : Side.Short;
            const collateralSymbol = sideEnum === Side.Long ? symbol : "USDC";
            
            const priceWithSlippage = new BN(0);
            
            console.error("Closing position:", { symbol, side, collateralSymbol });
            
            const txResult = await client.closePosition(
                symbol,
                collateralSymbol,
                priceWithSlippage,
                sideEnum,
                poolConfig,
                Privilege.None
            );
            
            const signature = await sendTransactionV3(
                this.provider.connection,
                txResult.instructions,
                this.wallet.payer,
                {
                    addressLookupTableAccounts: txResult.addressLookupTableAccounts || [],
                    preInstructions: txResult.preInstructions || [],
                    postInstructions: txResult.postInstructions || [],
                    additionalSigners: txResult.additionalSigners || [],
                    prioritizationFee: 50000,
                    skipPreflight: true
                }
            );
            
            await confirmTransactionV3(this.provider.connection, signature, "confirmed", 60000);

            return {
                success: true,
                signature: signature,
                closed: { symbol, side: side.toLowerCase() }
            };
        } catch (error) {
            console.error("Close position error:", error.message);
            return { success: false, error: error.message };
        }
    }
}

// CLI
async function main() {
    const args = process.argv.slice(2);
    
    if (args.length < 2) {
        console.log(JSON.stringify({
            success: false,
            error: "Usage: node flash_client_v3.js <private_key_base58> <command> [args...]"
        }));
        return;
    }

    const privateKey = args[0];
    const command = args[1];
    const bridge = new FlashBridgeV3(privateKey);

    let result;
    try {
        switch (command) {
            case "balance":
                result = await bridge.getBalance();
                break;
            case "pool":
                result = await bridge.getPoolInfo();
                break;
            case "position":
                result = args.length < 3
                    ? { success: false, error: "position requires: <symbol>" }
                    : await bridge.getPosition(args[2]);
                break;
            case "open":
                result = args.length < 6
                    ? { success: false, error: "open requires: <symbol> <side> <collateral_usd> <leverage>" }
                    : await bridge.openPosition(args[2], args[3], parseFloat(args[4]), parseFloat(args[5]));
                break;
            case "close":
                result = args.length < 4
                    ? { success: false, error: "close requires: <symbol> <side>" }
                    : await bridge.closePosition(args[2], args[3]);
                break;
            default:
                result = { success: false, error: "Unknown command: " + command };
        }
        console.log(JSON.stringify(result, null, 2));
    } catch (error) {
        console.log(JSON.stringify({ success: false, error: error.message }));
        process.exit(1);
    }
}

main().catch(console.error);
