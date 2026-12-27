<!-- Tarih / Saat: 2026-12-17 23:32 (+03:00) -->
# Quant & SMC Terminali V2 (Salt Okunur Karar Destek + Bar Replay + Paper Trading)

`XAUUSD` (`3m` / `5m` / `15m` / `30m` / `1H` / `4H`) ve `USTEC / NQ` (`3m` / `5m` / `15m` / `30m` / `1H` / `4H`) grafiklerini TradingView `Lightweight Charts™` karanlık tema arayüzünde; **cTrader Open API Canlı Push Akışı**, **30 Günlük M1 Önbellekli TradingView Tarzı Senkronize Bar Replay** ve **1-Tık Live/Replay Paper Trading Simülatörü** ile birleştiren yerel terminaldir.

> [!NOTE]
> Bu sistem **salt okunur karar destek** modundadır. cTrader veya MT5 hesabına **gerçek emir göndermez** ve ücretli API/anahtar kullanmaz.

---

## 1. V2 ile Eklenen Temel Özellikler

| Özellik | Açıklama |
|---|---|
| **cTrader Open API + MT5 Yedek** | `Spotware` Protobuf WebSocket/TCP üzerinden anlık bid/ask spread ve canlı `M1` bar push akışı; kimlik bilgileri boşsa otomatik `MT5 Live` veya `Bar Replay` yedeğine geçer. |
| **30 Günlük `M1` Önbelleği & Çoklu-TF (`3m/5m/15m/30m`)** | `backend/cache/{SYMBOL}_M1.pkl` üzerinden `M3`, `M5`, `M15`, `M30`, `1H`, `4H` mumlarını nedensel üretir. Kanıtlanmış `V10` motorları (`XAU V4 Flex`, `XAU M5 Scalp`, `NQ ORB Pro`) bozulmadan `tf_projector.py` üzerinden seçilen TF'ye yansıtılır. |
| **TradingView Tarzı Senkronize Bar Replay** | `✂ Bar Seç` makas modu, TR tarih/saat seçici, `1x–10x` hız, `+1m` kısmi mum adımlama. Split ekranda hem `XAUUSD` hem `USTEC` aynı `cursor_ts` saatinde sıfır gelecek sızıntısıyla ilerler. |
| **1-Tık Live & Replay Paper Simulator** | İzole `$10,000` `live` ve `replay` sanal hesapları. Aktif sinyalden **Paper Limit / Market Gir**, otomatik lot hesabı, aynı bar **önce SL** kuralı, `ECN ($7/lot)` / `Futures ($1.50/lot)` kesintisi ve tek tık `BE`, `+1.5R`, `%50 Kapat`, `Kapat` butonları. |

---

## 2. Adım Adım Ücretsiz cTrader Open API Kurulumu

cTrader Open API ücretsizdir ve herhangi bir Spotware / cTrader Demo veya Live broker hesabıyla çalışır:

1. **Uygulama Oluşturma:** [openapi.ctrader.com](https://openapi.ctrader.com/) adresine cTrader ID'niz ile giriş yapın ve **"Create New Application"** bölümünden bir uygulama oluşturun (Playground/Redirect URI: `https://openapi.ctrader.com/apps` veya `http://localhost:8000`).
2. **Client ID & Client Secret:** Uygulama onaylandıktan sonra **`CTRADER_CLIENT_ID`** ve **`CTRADER_CLIENT_SECRET`** değerlerini kopyalayın.
3. **Access Token Alma:** Aynı portalda **Playground / Get Token** kısmından hesabınız (`Trading` yerine `Accounts / Scope: view` veya standart scope; terminal emir göndermez) için **`CTRADER_ACCESS_TOKEN`** üretin.
4. **Account ID Bulma:** cTrader uygulamasında sol alt veya hesap detayındaki sayısal **`ctidTraderAccountId`** numarasını (`CTRADER_ACCOUNT_ID`) alın.
5. **`.env` Dosyasını Oluşturma:**
   [backend/.env.example](backend/.env.example) dosyasını `quant-terminal/backend/.env` adıyla kopyalayıp alanları doldurun:
   ```env
   CTRADER_CLIENT_ID=...
   CTRADER_CLIENT_SECRET=...
   CTRADER_ACCESS_TOKEN=...
   CTRADER_ACCOUNT_ID=12345678
   CTRADER_ENV=demo
   ```
6. **İlk 30 Günlük `M1` Senkronizasyonu:** Terminali açtıktan sonra üst çubuktaki **`⬇ 30G M1 Senkronize Et`** butonuna tıklayın (veya MT5 açıksa MT5 üzerinden otomatik 30 günlük `M1` çeker).

---

## 3. Başlatma ve Doğrulama Testleri

### Tek Tıkla Başlatma (Windows PowerShell)
```powershell
powershell -ExecutionPolicy Bypass -File ".\quant-terminal\start_terminal.ps1"
```
- **Arayüz:** `http://127.0.0.1:5173`
- **API / Swagger:** `http://127.0.0.1:8000/docs`

### Geliştirici Doğrulama Komutları
```powershell
# Backend testleri (V10 parite + M3/M5/M15/M30 causal + cursor_ts zero-lookahead + PaperBroker + cTrader fallback)
& ".\quant-terminal\backend\.venv\Scripts\pytest.exe" -v ".\quant-terminal\backend\tests\test_smoke.py"

# Frontend Production Build
Set-Location ".\quant-terminal\frontend"
npm run build
```
