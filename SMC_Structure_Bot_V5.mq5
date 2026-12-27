//+------------------------------------------------------------------+
//|                                         SMC_Structure_Bot_V5.mq5 |
//|   Multi-Asset Symmetric Liquidity Sweep Engine (FX / XAU / NQ)   |
//|   Tarih / Saat: 2026-11-26 16:33 (+03:00)                        |
//+------------------------------------------------------------------+
#property copyright "Quant SMC Engine"
#property version   "5.30"

#include <Trade\Trade.mqh>
CTrade trade;

enum ENUM_LIQUIDITY_MODE
  {
   LIQ_SESSION_RANGE = 0, // Seans Aralığı Killzone (Asya->LDN / LDN->NY)
   LIQ_ROLLING_SWING = 1  // Kayan Pencere Swing High/Low
  };

enum ENUM_ENTRY_MODE
  {
   ENTRY_SWEEP_STATEFUL_FVG = 0, // Çok Mumlu Sweep Hafızası + FVG (v3.1 Motoru)
   ENTRY_SWEEP_DISPLACEMENT = 1, // Tek Mum Sweep + Güçlü Displacement
   ENTRY_SWEEP_PLUS_FVG     = 2  // 2 Mum (Bar 2 Sweep + Bar 1-3 FVG)
  };

enum ENUM_RISK_BASE
  {
   RISK_BALANCE    = 0, // Bakiye (Balance)
   RISK_EQUITY     = 1, // Varlık (Equity)
   RISK_MIN_BAL_EQ = 2  // Min(Bakiye, Varlık) — Prop Güvenli
  };

enum ENUM_VWAP_MODE
  {
   VWAP_DAILY  = 0, // Günlük VWAP (00:00 Reset)
   VWAP_WEEKLY = 1  // Haftalık VWAP (Pazartesi 00:00 Reset)
  };

enum ENUM_PROP_DD_MODE
  {
   PROP_DD_STATIC   = 0, // Statik DD (FTMO / FundedNext / 5ers: Başlangıç Bakiyesi)
   PROP_DD_TRAILING = 1  // Trailing DD (Zirve High-Water-Mark Takip)
  };

//=== 1. Zaman Dilimi ve Giriş Modu ===
input ENUM_TIMEFRAMES     InpSignalTF       = PERIOD_M15;               // Ana Sinyal Zaman Dilimi (M5 / M15)
input ENUM_LIQUIDITY_MODE InpLiquidityMode  = LIQ_SESSION_RANGE;        // Likidite Modeli
input ENUM_ENTRY_MODE     InpEntryMode      = ENTRY_SWEEP_DISPLACEMENT; // Giriş Modeli
input bool                InpAllowBuy       = true;                     // Alış (Long) İşlemlerine İzin Ver
input bool                InpAllowSell      = true;                     // Satış (Short) İşlemlerine İzin Ver

//=== 2. Risk ve Pozisyon Boyutu ===
input ENUM_RISK_BASE  InpRiskBase           = RISK_MIN_BAL_EQ;          // Risk Hesaplama Tabanı
input double          InpRiskPercent        = 0.5;                      // İşlem Başına Risk (%)
input double          InpRiskReward         = 2.0;                      // Risk / Ödül Oranı (R)
input double          InpMarginSafetyPct    = 90.0;                     // Maksimum Serbest Marj Kullanımı (%)

//=== 3. ATR Tabanlı SL ve Çoklu Varlık (FX / XAU / NQ) ===
input bool            InpUseATR_SL          = true;                     // Dinamik ATR SL Kullan (Çoklu Varlık)
input int             InpATRPeriod          = 14;                       // ATR Periyodu (Sinyal TF)
input double          InpMinATRMult         = 0.60;                     // Minimum SL (ATR Çarpanı)
input double          InpMaxATRMult         = 3.00;                     // Maksimum SL (ATR Çarpanı)
input double          InpBufferATRMult      = 0.15;                     // Sweep Güvenlik Payı (ATR Çarpanı)
input bool            InpUseMinSLPipFloor   = true;                     // ATR Modunda da Min SL Pip Tabanı Uygula (Hibrit)
input double          InpMinSLPips          = 10.0;                     // Min SL Tabanı / Sabit Min SL (pip)
input double          InpMaxSLPips          = 30.0;                     // Sabit Mod: Maksimum SL (pip)
input double          InpSLBufferPips       = 1.0;                      // Sabit Mod: Güvenlik Payı (pip)
input double          InpPipSizeOverride    = 0.0;                      // Manuel Pip Büyüklüğü (0 = Otomatik)

//=== 4. Likidite Sweep ve Displacement Kalitesi ===
input int             InpLiquidityLookback  = 20;                       // Swing Bakış Penceresi (Rolling Mod)
input int             InpSweepMemoryBars    = 8;                        // Rolling Mod + Stateful FVG: Sweep Hafıza Penceresi (Mum)
input int             InpSweepCooldownBars  = 6;                        // Aynı Yönde Sweep Bekleme Süresi (Mum)
input double          InpMinBodyATR         = 0.35;                     // Min. Displacement Gövdesi (ATR, 0=Kapalı)
input double          InpMinClosePosPct     = 0.60;                     // Min. Kapanış Gücü (Sadece Tek Mum Modu, 0=Kapalı)

//=== 5. Seans Range Killzone Ayarları (LIQ_SESSION_RANGE) ===
input bool            InpUseLondonKillzone  = true;                     // Londra Killzone Aktif (Asya Aralığını Süpür)
input int             InpAsiaStartHour      = 0;                        // Asya Referans Başlangıç Saati
input int             InpAsiaEndHour        = 8;                        // Asya Referans Bitiş Saati
input int             InpLondonStartHour    = 9;                        // Londra Killzone Başlangıç Saati
input int             InpLondonEndHour      = 12;                       // Londra Killzone Bitiş Saati
input bool            InpUseNYKillzone      = true;                     // NY Killzone Aktif (Londra Aralığını Süpür)
input int             InpNYRefStartHour     = 9;                        // NY Referans Başlangıç Saati
input int             InpNYRefEndHour       = 14;                       // NY Referans Bitiş Saati
input int             InpNYStartHour        = 15;                       // NY Killzone Başlangıç Saati
input int             InpNYEndHour          = 17;                       // NY Killzone Bitiş Saati
input int             InpMaxTradesPerSession = 1;                       // Seans Başına Maksimum İşlem Sayısı

//=== 6. Simetrik HTF Trend ve Uzama (Extension) Filtresi ===
input bool            InpUseHTFTrend        = false;                    // HTF EMA Trend Filtresi (Killzone için varsayılan kapalı)
input ENUM_TIMEFRAMES InpHTFTimeframe       = PERIOD_H1;                // HTF Zaman Dilimi (H1 / H4)
input int             InpHTFEMAPeriod       = 200;                      // HTF EMA Periyodu
input bool            InpUseHTFSlope        = false;                    // HTF EMA Eğim Şartı (Simetrik)
input int             InpHTFSlopeBars       = 5;                        // HTF Eğim Karşılaştırma Mum Sayısı
input bool            InpUseExtensionFilter = false;                    // HTF EMA Aşırı Uzama Filtresi
input int             InpExtEMAPeriod       = 50;                       // Uzama Filtresi EMA Periyodu (HTF)
input double          InpMaxExtATR          = 2.0;                      // EMA'dan Maks. Uzaklık (HTF ATR)

//=== 7. VWAP ve Spread Filtresi ===
input bool            InpUseVWAPFilter      = false;                    // VWAP Yön Filtresini Aktif Et
input ENUM_VWAP_MODE  InpVWAPMode           = VWAP_DAILY;               // VWAP Sıfırlama Periyodu
input double          InpMaxSpreadATR       = 0.25;                     // Maks. Spread (Sinyal ATR Oranı, 0=Kapalı)
input int             InpMaxSpreadPoints    = 0;                        // Maks. Sabit Spread (Point, 0=Kapalı)
input int             InpSpreadRetrySec     = 15;                       // Spread Yüksekse Tekrar Deneme Limiti (sn)

//=== 8. Pozisyon Yönetimi (Temiz Çekirdek) ===
input bool            InpUseBreakeven       = false;                    // Başabaş (BE) Aktif Et
input double          InpBreakevenR         = 1.0;                      // BE Tetikleme R Seviyesi
input int             InpBEBufferPoints     = 5;                        // BE Komisyon Tamponu (Point)
input bool            InpUsePartialTP       = false;                    // Kısmi Kâr Alımı Aktif Et
input double          InpPartialTPR         = 1.0;                      // Kısmi Kâr Alım R Seviyesi
input double          InpPartialClosePct    = 50.0;                     // Kapatılacak Pozisyon Oranı (%)
input bool            InpUseTimeStop        = false;                    // Mum Bazlı Zaman Durdurma Aktif Et
input int             InpMaxHoldBars        = 24;                       // Maksimum Tutma Süresi (Sinyal Mumu)

//=== 9. Seans (Rolling Mod), Gün Sonu (EOD) ve Genel Yönetim ===
input bool            InpUseSessionFilter   = false;                    // Saat Filtresi (Sadece LIQ_ROLLING_SWING)
input int             InpSessionStartHour   = 8;                        // Seans Başlangıç Saati (Sunucu)
input int             InpSessionStartMin    = 0;                        // Seans Başlangıç Dakikası
input int             InpSessionEndHour     = 20;                       // Seans Bitiş Saati (Sunucu)
input int             InpSessionEndMin      = 0;                        // Seans Bitiş Dakikası
input bool            InpCloseEOD           = true;                     // Gün Sonunda Açık Pozisyonları Kapat
input int             InpEODHour            = 21;                       // Gün Sonu Kapatma Saati
input int             InpEODMin             = 45;                       // Gün Sonu Kapatma Dakikası
input int             InpNoNewEntryBeforeEODMin = 60;                   // EOD Öncesi Yeni Giriş Engeli (Dakika)
input bool            InpTradeFriday        = true;                     // Cuma Günü Yeni İşlem Aç
input bool            InpUseFridayEarlyEOD  = true;                     // Cuma Erken Gün Sonu Kapanışı (Hafta Sonu Koruması)
input int             InpFridayEODHour      = 20;                       // Cuma EOD Kapatma Saati
input int             InpFridayEODMin       = 30;                       // Cuma EOD Kapatma Dakikası
input bool            InpOnePositionAtATime = true;                     // Aynı Anda Tek Açık Pozisyon
input ulong           InpMagicNumber        = 202650;                   // Bot Kimlik Numarası
input bool            InpUseBlankComment    = false;                    // Emir Yorumunu Boş Bırak (Canlı Prop Gizlilik)
input bool            InpShowDashboard      = true;                     // Grafikte Canlı Prop Durum Paneli Göster
input bool            InpDebugLogs          = false;                    // Detaylı Filtre/Red Günlükleri

//=== 10. Prop Firm Kalkanı (FTMO / FundedNext / The5ers / Trailing) ===
input bool              InpUsePropGuard          = true;           // Prop Firm Koruma Kalkanını Aktif Et
input ENUM_PROP_DD_MODE InpPropDDMode            = PROP_DD_STATIC; // Toplam DD Modu (Statik / Trailing)
input double            InpPropInitialBalance    = 0.0;            // Statik Referans Bakiye (0 = Başlangıçta Otomatik)
input double            InpPropDailySoftLossPct  = 2.0;            // Günlük Yumuşak Zarar Limiti (%, Yeni Giriş Durur)
input double            InpPropDailyHardLossPct  = 3.5;            // Günlük Acil Kill-Switch (%, Pozisyonları Kapatır)
input double            InpPropMaxTotalDDPct     = 7.5;            // Toplam Maks. DD Kill-Switch (%, Firma %8-%10 Tamponu)
input double            InpPropDailyProfitCapPct = 0.0;            // Günlük Kâr Tavanı / Consistency (%, 0 = Kapalı)
input bool              InpPropReduceRiskInDD    = true;           // Drawdown'da Riski Otomatik Kıs
input double            InpPropDDTriggerPct      = 3.0;            // Risk Kısma Başlangıç DD Eşiği (Zirveden %)
input double            InpPropRiskScaleFactor   = 0.5;            // DD İçinde Risk Çarpanı (0.5 = Yarı Risk)
input int               InpMaxAccountPositions   = 2;              // Hesap Geneli Maks. Eşzamanlı Pozisyon (0 = Sınırsız)
input double            InpMaxAccountOpenRiskPct = 1.5;            // Hesap Geneli Maks. Toplam Açık Risk (%, 0 = Sınırsız)
input bool              InpPropCloseAllOnKill    = true;           // Kill-Switch'te Tüm Bot Pozisyonlarını (Tüm Pariteler) Kapat

//=== 11. Ekonomik Takvim Haber Filtresi (Canlı / Demo Prop) ===
input bool   InpUseNewsFilter  = true; // Yüksek Önemli (Kırmızı) Haber Filtresi (Canlı/Demo)
input int    InpNewsMinsBefore = 15;   // Haber Öncesi Giriş Engeli (Dakika)
input int    InpNewsMinsAfter  = 15;   // Haber Sonrası Giriş Engeli (Dakika)
input string InpNewsCurrencies = "";   // İzlenecek Para Birimleri (Boş = Sembolden Otomatik, örn: USD,EUR)

struct PosState
  {
   long   posId;
   double initialRisk;
   bool   partialDone;
  };

ENUM_TIMEFRAMES g_signalTF          = PERIOD_M15;
ENUM_TIMEFRAMES g_htfTF             = PERIOD_H1;
int             g_signalBarSec      = 900;
datetime        g_lastProcessedBar  = 0;
datetime        g_lastHighSweep     = 0;
datetime        g_lastLowSweep      = 0;

datetime        g_sessionDay        = 0;
int             g_ldnTradesToday    = 0;
int             g_nyTradesToday     = 0;
datetime        g_ldnLastTradeTime  = 0;
datetime        g_nyLastTradeTime   = 0;

int             g_atrHandle         = INVALID_HANDLE;
int             g_htfEmaHandle      = INVALID_HANDLE;
int             g_extEmaHandle      = INVALID_HANDLE;
int             g_htfAtrHandle      = INVALID_HANDLE;

bool            g_isTester            = false;
double          g_propInitialBalance  = 0.0;
double          g_propHighWaterMark   = 0.0;
datetime        g_propDayDate         = 0;
double          g_propDayStartRef     = 0.0;
bool            g_propDailySoftLocked = false;
bool            g_propDailyHardLocked = false;
bool            g_propDailyProfitLocked = false;
bool            g_propTotalLocked     = false;

datetime        g_lastNewsCheck       = 0;
bool            g_newsBlocked         = false;
string          g_newsBlockReason     = "";
datetime        g_lastDashboardUpdate = 0;
string          g_watchedCurrencies[];

PosState        g_posStates[];

//+------------------------------------------------------------------+
//| İsteğe Bağlı Hata Ayıklama Günlüğü                               |
//+------------------------------------------------------------------+
void DebugLog(string msg)
  {
   if(InpDebugLogs)
      Print("[SMC_V5] ", msg);
  }

//+------------------------------------------------------------------+
//| Çoklu Varlık Pip Büyüklüğü                                       |
//+------------------------------------------------------------------+
double GetPipSize()
  {
   if(InpPipSizeOverride > 0.0)
      return InpPipSizeOverride;

   string sym = _Symbol;
   StringToUpper(sym);

   if(StringFind(sym, "XAU") >= 0 || StringFind(sym, "GOLD") >= 0)
      return 0.10;

   if(StringFind(sym, "US100") >= 0 || StringFind(sym, "NAS100") >= 0 ||
      StringFind(sym, "USTEC") >= 0 || StringFind(sym, "NDX") >= 0 ||
      StringFind(sym, "NQ") >= 0    || StringFind(sym, "US30") >= 0 ||
      StringFind(sym, "US500") >= 0 || StringFind(sym, "SPX") >= 0 ||
      StringFind(sym, "DAX") >= 0   || StringFind(sym, "GER") >= 0)
      return 1.0;

   if(_Digits == 3 || _Digits == 5)
      return 10.0 * _Point;

   return _Point;
  }

//+------------------------------------------------------------------+
//| Prop Firm Durum Kalıcılığı (GlobalVariable Yardımcıları)         |
//+------------------------------------------------------------------+
string GetPropGVKey(string suffix)
  {
   return "SMCV5P_" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + "_" + suffix;
  }

void SavePropState()
  {
   if(g_isTester)
      return;

   GlobalVariableSet(GetPropGVKey("INIT_BAL"), g_propInitialBalance);
   GlobalVariableSet(GetPropGVKey("HWM"), g_propHighWaterMark);
   GlobalVariableSet(GetPropGVKey("DAY_DATE"), (double)g_propDayDate);
   GlobalVariableSet(GetPropGVKey("DAY_REF"), g_propDayStartRef);
   GlobalVariableSet(GetPropGVKey("TOT_LOCK"), g_propTotalLocked ? 1.0 : 0.0);
  }

void InitPropState()
  {
   double curBal = AccountInfoDouble(ACCOUNT_BALANCE);
   double curEq  = AccountInfoDouble(ACCOUNT_EQUITY);
   double curMax = MathMax(curBal, curEq);

   MqlDateTime nowDt;
   TimeCurrent(nowDt);
   nowDt.hour = 0;
   nowDt.min  = 0;
   nowDt.sec  = 0;
   datetime todayStart = StructToTime(nowDt);

   g_propInitialBalance    = (InpPropInitialBalance > 0.0) ? InpPropInitialBalance : curBal;
   g_propHighWaterMark     = MathMax(g_propInitialBalance, curMax);
   g_propDayDate           = todayStart;
   g_propDayStartRef       = curMax;
   g_propDailySoftLocked   = false;
   g_propDailyHardLocked   = false;
   g_propDailyProfitLocked = false;
   g_propTotalLocked       = false;

   if(!g_isTester)
     {
      string initKey = GetPropGVKey("INIT_BAL");
      string hwmKey  = GetPropGVKey("HWM");
      string dayKey  = GetPropGVKey("DAY_DATE");
      string refKey  = GetPropGVKey("DAY_REF");
      string lockKey = GetPropGVKey("TOT_LOCK");

      if(InpPropInitialBalance <= 0.0 && GlobalVariableCheck(initKey))
        {
         double savedInit = GlobalVariableGet(initKey);
         if(savedInit > 0.0)
            g_propInitialBalance = savedInit;
        }
      if(GlobalVariableCheck(hwmKey))
        {
         double savedHwm = GlobalVariableGet(hwmKey);
         if(savedHwm > g_propHighWaterMark)
            g_propHighWaterMark = savedHwm;
        }
      if(GlobalVariableCheck(dayKey) && GlobalVariableCheck(refKey))
        {
         datetime savedDay = (datetime)MathRound(GlobalVariableGet(dayKey));
         double   savedRef = GlobalVariableGet(refKey);
         if(savedDay == todayStart && savedRef > 0.0)
            g_propDayStartRef = savedRef;
        }
      if(GlobalVariableCheck(lockKey))
         g_propTotalLocked = (GlobalVariableGet(lockKey) > 0.5);

      SavePropState();
     }
  }

//+------------------------------------------------------------------+
//| Haber Filtresi İçin Para Birimlerini Hazırla                     |
//+------------------------------------------------------------------+
void AddWatchedCurrency(string cur)
  {
   StringTrimLeft(cur);
   StringTrimRight(cur);
   StringToUpper(cur);
   if(StringLen(cur) < 3)
      return;

   int sz = ArraySize(g_watchedCurrencies);
   for(int i = 0; i < sz; i++)
     {
      if(g_watchedCurrencies[i] == cur)
         return;
     }

   ArrayResize(g_watchedCurrencies, sz + 1);
   g_watchedCurrencies[sz] = cur;
  }

void InitWatchedCurrencies()
  {
   ArrayResize(g_watchedCurrencies, 0);

   if(StringLen(InpNewsCurrencies) > 0)
     {
      string parts[];
      int count = StringSplit(InpNewsCurrencies, ',', parts);
      for(int i = 0; i < count; i++)
         AddWatchedCurrency(parts[i]);
      return;
     }

   string sym = _Symbol;
   StringToUpper(sym);

   if(StringFind(sym, "XAU") >= 0   || StringFind(sym, "GOLD") >= 0  ||
      StringFind(sym, "US100") >= 0 || StringFind(sym, "NAS100") >= 0 ||
      StringFind(sym, "USTEC") >= 0 || StringFind(sym, "NDX") >= 0    ||
      StringFind(sym, "NQ") >= 0    || StringFind(sym, "US30") >= 0   ||
      StringFind(sym, "US500") >= 0 || StringFind(sym, "SPX") >= 0)
     {
      AddWatchedCurrency("USD");
      return;
     }

   if(StringFind(sym, "DAX") >= 0 || StringFind(sym, "GER") >= 0)
     {
      AddWatchedCurrency("EUR");
      AddWatchedCurrency("USD");
      return;
     }

   AddWatchedCurrency(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_BASE));
   AddWatchedCurrency(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT));
  }

bool IsCurrencyWatched(const string cur)
  {
   string upper = cur;
   StringToUpper(upper);
   int sz = ArraySize(g_watchedCurrencies);
   for(int i = 0; i < sz; i++)
     {
      if(g_watchedCurrencies[i] == upper)
         return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Expert initialization function                                   |
//+------------------------------------------------------------------+
int OnInit()
  {
   if(InpRiskReward <= 0.0 || InpRiskPercent <= 0.0)
     {
      Print("Geçersiz risk veya R:R parametresi!");
      return(INIT_PARAMETERS_INCORRECT);
     }

   g_isTester     = (bool)MQLInfoInteger(MQL_TESTER);
   g_signalTF     = (InpSignalTF == PERIOD_CURRENT) ? (ENUM_TIMEFRAMES)_Period : InpSignalTF;
   g_htfTF        = (InpHTFTimeframe == PERIOD_CURRENT) ? (ENUM_TIMEFRAMES)_Period : InpHTFTimeframe;
   g_signalBarSec = PeriodSeconds(g_signalTF);

   if(g_signalBarSec <= 0)
     {
      Print("Geçersiz sinyal zaman dilimi!");
      return(INIT_PARAMETERS_INCORRECT);
     }

   if(InpUsePropGuard && InpPropDailyHardLossPct > 0.0 && InpPropDailySoftLossPct > InpPropDailyHardLossPct)
      Print("[PROP UYARI] Yumuşak günlük limit sert limitten büyük; sert limit devralacaktır.");

   trade.SetExpertMagicNumber(InpMagicNumber);
   trade.SetDeviationInPoints(20);
   trade.SetTypeFillingBySymbol(_Symbol);

   ArrayResize(g_posStates, 0);
   g_sessionDay          = 0;
   g_ldnTradesToday      = 0;
   g_nyTradesToday       = 0;
   g_ldnLastTradeTime    = 0;
   g_nyLastTradeTime     = 0;
   g_lastNewsCheck       = 0;
   g_newsBlocked         = false;
   g_newsBlockReason     = "";
   g_lastDashboardUpdate = 0;

   InitWatchedCurrencies();
   InitPropState();

   g_atrHandle = iATR(_Symbol, g_signalTF, InpATRPeriod);
   if(g_atrHandle == INVALID_HANDLE)
     {
      Print("Sinyal ATR göstergesi başlatılamadı!");
      return(INIT_FAILED);
     }

   if(InpUseHTFTrend)
     {
      g_htfEmaHandle = iMA(_Symbol, g_htfTF, InpHTFEMAPeriod, 0, MODE_EMA, PRICE_CLOSE);
      if(g_htfEmaHandle == INVALID_HANDLE)
        {
         Print("HTF EMA göstergesi başlatılamadı!");
         return(INIT_FAILED);
        }
     }

   if(InpUseExtensionFilter)
     {
      g_extEmaHandle = iMA(_Symbol, g_htfTF, InpExtEMAPeriod, 0, MODE_EMA, PRICE_CLOSE);
      g_htfAtrHandle = iATR(_Symbol, g_htfTF, InpATRPeriod);
      if(g_extEmaHandle == INVALID_HANDLE || g_htfAtrHandle == INVALID_HANDLE)
        {
         Print("Uzama (Extension) göstergeleri başlatılamadı!");
         return(INIT_FAILED);
        }
     }

   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
//| Expert deinitialization function                                 |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   if(g_atrHandle != INVALID_HANDLE)
      IndicatorRelease(g_atrHandle);
   if(g_htfEmaHandle != INVALID_HANDLE)
      IndicatorRelease(g_htfEmaHandle);
   if(g_extEmaHandle != INVALID_HANDLE)
      IndicatorRelease(g_extEmaHandle);
   if(g_htfAtrHandle != INVALID_HANDLE)
      IndicatorRelease(g_htfAtrHandle);

   if(InpShowDashboard && (!g_isTester || (bool)MQLInfoInteger(MQL_VISUAL_MODE)))
      Comment("");
  }

//+------------------------------------------------------------------+
//| Gösterge Tek Değer Okuma Yardımcısı (Kapanmış Mum)               |
//+------------------------------------------------------------------+
double GetClosedIndicatorValue(int handle, int shift)
  {
   if(handle == INVALID_HANDLE)
      return 0.0;

   double buf[];
   ArraySetAsSeries(buf, true);
   if(CopyBuffer(handle, 0, shift, 1, buf) <= 0)
      return 0.0;

   return buf[0];
  }

//+------------------------------------------------------------------+
//| Günlük Seans Sayaçlarını Sıfırla                                 |
//+------------------------------------------------------------------+
void ResetSessionCountersIfNewDay(datetime dayStart)
  {
   if(dayStart != g_sessionDay)
     {
      g_sessionDay       = dayStart;
      g_ldnTradesToday   = 0;
      g_nyTradesToday    = 0;
      g_ldnLastTradeTime = 0;
      g_nyLastTradeTime  = 0;
     }
  }

//+------------------------------------------------------------------+
//| Saat Penceresi Kontrolü [startHour, endHour)                     |
//+------------------------------------------------------------------+
bool IsHourInWindow(int hour, int startHour, int endHour)
  {
   if(startHour == endHour)
      return false;

   if(startHour < endHour)
      return (hour >= startHour && hour < endHour);

   return (hour >= startHour || hour < endHour);
  }

//+------------------------------------------------------------------+
//| Killzone Penceresi Başlangıç Zamanını Hesapla                    |
//+------------------------------------------------------------------+
datetime GetKillzoneStartTime(datetime dayStart, int bar1Hour, int startHour, int endHour)
  {
   datetime kzStart = dayStart + (datetime)(startHour * 3600);
   if(startHour > endHour && bar1Hour < endHour)
      kzStart -= 86400;
   return kzStart;
  }

//+------------------------------------------------------------------+
//| Tek Mum Üzerinden Sweep ve Ekstremum Durumunu Güncelle           |
//+------------------------------------------------------------------+
void UpdateSweepStateFromBar(double barHigh, double barLow,
                             double rangeHigh, double rangeLow,
                             bool &highSwept, double &sweepExtremeHigh,
                             bool &lowSwept, double &sweepExtremeLow)
  {
   if(barHigh > rangeHigh)
     {
      highSwept = true;
      if(barHigh > sweepExtremeHigh)
         sweepExtremeHigh = barHigh;
     }
   else if(highSwept && barHigh > sweepExtremeHigh)
     {
      sweepExtremeHigh = barHigh;
     }

   if(barLow < rangeLow)
     {
      lowSwept = true;
      if(barLow < sweepExtremeLow)
         sweepExtremeLow = barLow;
     }
   else if(lowSwept && barLow < sweepExtremeLow)
     {
      sweepExtremeLow = barLow;
     }
  }

//+------------------------------------------------------------------+
//| Yeniden Başlatma Korumalı Killzone Sweep Hafıza Taraması         |
//+------------------------------------------------------------------+
void ScanKillzoneSweepState(datetime scanFrom, datetime bar1Time,
                            double rangeHigh, double rangeLow,
                            bool &highSwept, double &sweepExtremeHigh,
                            bool &lowSwept, double &sweepExtremeLow)
  {
   highSwept        = false;
   lowSwept         = false;
   sweepExtremeHigh = 0.0;
   sweepExtremeLow  = DBL_MAX;

   if(scanFrom > bar1Time)
      return;

   MqlRates kzRates[];
   int copied = CopyRates(_Symbol, g_signalTF, scanFrom, bar1Time, kzRates);
   if(copied <= 0)
      return;

   for(int i = 0; i < copied; i++)
     {
      UpdateSweepStateFromBar(kzRates[i].high, kzRates[i].low,
                              rangeHigh, rangeLow,
                              highSwept, sweepExtremeHigh,
                              lowSwept, sweepExtremeLow);
     }
  }

//+------------------------------------------------------------------+
//| Seans Referans Aralığını Hesapla (Sıfır Gelecek Sızıntısı)       |
//+------------------------------------------------------------------+
bool GetSessionRange(datetime dayStart, int refStartHour, int refEndHour,
                     datetime sweepBarTime, double &rangeHigh, double &rangeLow)
  {
   datetime refStart = dayStart + (datetime)(refStartHour * 3600);
   datetime refEnd   = dayStart + (datetime)(refEndHour * 3600);

   if(refStartHour > refEndHour)
      refStart -= 86400;

   if(refEnd <= refStart || sweepBarTime < refEnd)
      return false;

   MqlRates refRates[];
   int copied = CopyRates(_Symbol, g_signalTF, refStart, refEnd - 1, refRates);
   if(copied < 2)
      return false;

   rangeHigh = refRates[0].high;
   rangeLow  = refRates[0].low;

   for(int i = 1; i < copied; i++)
     {
      if(refRates[i].high > rangeHigh)
         rangeHigh = refRates[i].high;
      if(refRates[i].low < rangeLow)
         rangeLow = refRates[i].low;
     }

   return (rangeHigh > rangeLow);
  }

//+------------------------------------------------------------------+
//| Aktif Gün Sonu (EOD) Kapatma Dakikasını Hesapla                  |
//+------------------------------------------------------------------+
int GetActiveEODMinutes(const MqlDateTime &dt)
  {
   if(InpUseFridayEarlyEOD && dt.day_of_week == FRIDAY)
      return (InpFridayEODHour * 60 + InpFridayEODMin);
   return (InpEODHour * 60 + InpEODMin);
  }

//+------------------------------------------------------------------+
//| Seans (Rolling Mod) ve EOD Giriş Kontrolü                        |
//+------------------------------------------------------------------+
bool IsEntryTimeBlocked(datetime barTime)
  {
   MqlDateTime barDt;
   TimeToStruct(barTime, barDt);

   if(!InpTradeFriday && barDt.day_of_week == FRIDAY)
      return true;

   int nowMins = barDt.hour * 60 + barDt.min;

   if(InpCloseEOD)
     {
      int eodMins       = GetActiveEODMinutes(barDt);
      int blockFromMins = MathMax(0, eodMins - MathMax(0, InpNoNewEntryBeforeEODMin));
      if(nowMins >= blockFromMins)
         return true;
     }

   if(InpLiquidityMode == LIQ_ROLLING_SWING && InpUseSessionFilter)
     {
      int startMins = InpSessionStartHour * 60 + InpSessionStartMin;
      int endMins   = InpSessionEndHour * 60 + InpSessionEndMin;
      bool inSession = (startMins <= endMins)
                       ? (nowMins >= startMins && nowMins < endMins)
                       : (nowMins >= startMins || nowMins < endMins);
      if(!inSession)
         return true;
     }

   return false;
  }

//+------------------------------------------------------------------+
//| Risk Hesaplama Sermaye Tabanı ve Etkin Risk Oranı                |
//+------------------------------------------------------------------+
double GetRiskCapitalBase()
  {
   double bal = AccountInfoDouble(ACCOUNT_BALANCE);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);

   if(InpRiskBase == RISK_EQUITY)
      return eq;
   if(InpRiskBase == RISK_MIN_BAL_EQ)
      return MathMin(bal, eq);
   return bal;
  }

double GetEffectiveRiskPercent()
  {
   double riskPct = InpRiskPercent;

   if(InpUsePropGuard && InpPropReduceRiskInDD &&
      InpPropDDTriggerPct > 0.0 && g_propHighWaterMark > 0.0)
     {
      double curEq = AccountInfoDouble(ACCOUNT_EQUITY);
      double peakDDPct = (curEq < g_propHighWaterMark)
                         ? ((g_propHighWaterMark - curEq) / g_propHighWaterMark * 100.0)
                         : 0.0;
      if(peakDDPct >= InpPropDDTriggerPct)
        {
         double factor = MathMax(0.1, MathMin(1.0, InpPropRiskScaleFactor));
         riskPct *= factor;
        }
     }

   return riskPct;
  }

//+------------------------------------------------------------------+
//| Prop Firm Kalkanı (Günlük / Toplam Statik & Trailing DD)         |
//+------------------------------------------------------------------+
void ClosePositionsForKillSwitch()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(!PositionSelectByTicket(ticket))
         continue;

      ulong magic = (ulong)PositionGetInteger(POSITION_MAGIC);
      if(magic != InpMagicNumber)
         continue;

      if(!InpPropCloseAllOnKill && PositionGetString(POSITION_SYMBOL) != _Symbol)
         continue;

      trade.PositionClose(ticket);
     }
  }

void ComputePropMetrics(double &dailyPLPct, double &dailyLossPct, double &totalDDPct, double &ddRefBase)
  {
   double curBal = AccountInfoDouble(ACCOUNT_BALANCE);
   double curEq  = AccountInfoDouble(ACCOUNT_EQUITY);

   dailyPLPct   = (g_propDayStartRef > 0.0) ? ((curEq - g_propDayStartRef) / g_propDayStartRef * 100.0) : 0.0;
   dailyLossPct = (dailyPLPct < 0.0) ? (-dailyPLPct) : 0.0;

   ddRefBase    = (InpPropDDMode == PROP_DD_TRAILING) ? g_propHighWaterMark : g_propInitialBalance;
   totalDDPct   = (ddRefBase > 0.0 && curEq < ddRefBase)
                  ? ((ddRefBase - curEq) / ddRefBase * 100.0)
                  : 0.0;
   double peakCheck = MathMax(curBal, curEq);
   if(peakCheck > g_propHighWaterMark)
      g_propHighWaterMark = peakCheck;
  }

void UpdateAndCheckPropGuard(const MqlDateTime &dt)
  {
   MqlDateTime dayDt = dt;
   dayDt.hour = 0;
   dayDt.min  = 0;
   dayDt.sec  = 0;
   datetime todayStart = StructToTime(dayDt);

   double curBal = AccountInfoDouble(ACCOUNT_BALANCE);
   double curEq  = AccountInfoDouble(ACCOUNT_EQUITY);
   double curMax = MathMax(curBal, curEq);

   bool stateChanged = false;

   if(todayStart != g_propDayDate)
     {
      g_propDayDate           = todayStart;
      g_propDayStartRef       = curMax;
      g_propDailySoftLocked   = false;
      g_propDailyHardLocked   = false;
      g_propDailyProfitLocked = false;
      stateChanged            = true;
     }

   if(curMax > g_propHighWaterMark)
     {
      g_propHighWaterMark = curMax;
      stateChanged        = true;
     }

   if(!InpUsePropGuard)
     {
      if(stateChanged)
         SavePropState();
      return;
     }

   double dailyPLPct = 0.0, dailyLossPct = 0.0, totalDDPct = 0.0, ddRefBase = 0.0;
   ComputePropMetrics(dailyPLPct, dailyLossPct, totalDDPct, ddRefBase);

   if(InpPropMaxTotalDDPct > 0.0 && totalDDPct >= InpPropMaxTotalDDPct)
     {
      if(!g_propTotalLocked)
        {
         g_propTotalLocked = true;
         stateChanged      = true;
         Print("[PROP KILL] Toplam DD limiti aşıldı (%", DoubleToString(totalDDPct, 2),
               " >= %", DoubleToString(InpPropMaxTotalDDPct, 2), "). Tüm bot pozisyonları kapatılıyor.");
        }
      ClosePositionsForKillSwitch();
     }
   else if(InpPropDailyHardLossPct > 0.0 && dailyLossPct >= InpPropDailyHardLossPct)
     {
      if(!g_propDailyHardLocked)
        {
         g_propDailyHardLocked = true;
         g_propDailySoftLocked = true;
         Print("[PROP KILL] Günlük acil zarar limiti aşıldı (%", DoubleToString(dailyLossPct, 2),
               " >= %", DoubleToString(InpPropDailyHardLossPct, 2), "). Pozisyonlar kapatılıyor.");
        }
      ClosePositionsForKillSwitch();
     }
   else if(InpPropDailySoftLossPct > 0.0 && dailyLossPct >= InpPropDailySoftLossPct)
     {
      if(!g_propDailySoftLocked)
        {
         g_propDailySoftLocked = true;
         DebugLog("Prop günlük yumuşak zarar limiti (%" + DoubleToString(dailyLossPct, 2) + "): yeni girişler durduruldu.");
        }
     }

   if(InpPropDailyProfitCapPct > 0.0 && dailyPLPct >= InpPropDailyProfitCapPct)
     {
      if(!g_propDailyProfitLocked)
        {
         g_propDailyProfitLocked = true;
         DebugLog("Prop günlük kâr tavanı (%" + DoubleToString(dailyPLPct, 2) + "): yeni girişler durduruldu.");
        }
     }

   if(stateChanged)
      SavePropState();
  }

bool IsPropEntryAllowed()
  {
   if(!InpUsePropGuard)
      return true;
   return !(g_propTotalLocked || g_propDailyHardLocked || g_propDailySoftLocked || g_propDailyProfitLocked);
  }

//+------------------------------------------------------------------+
//| Hesap Geneli Pozisyon Sayısı ve Açık Risk (%)                    |
//+------------------------------------------------------------------+
int CountAccountPositions()
  {
   return PositionsTotal();
  }

double GetAccountOpenRiskPct()
  {
   double baseCapital = GetRiskCapitalBase();
   if(baseCapital <= 0.0)
      return 0.0;

   double totalRiskUsd = 0.0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(!PositionSelectByTicket(ticket))
         continue;

      string sym       = PositionGetString(POSITION_SYMBOL);
      long   posType   = PositionGetInteger(POSITION_TYPE);
      double openPrice = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl        = PositionGetDouble(POSITION_SL);
      double vol       = PositionGetDouble(POSITION_VOLUME);

      if(sl <= 0.0)
        {
         totalRiskUsd += baseCapital * (InpRiskPercent / 100.0);
         continue;
        }

      double riskDist = (posType == POSITION_TYPE_BUY) ? (openPrice - sl) : (sl - openPrice);
      if(riskDist <= 0.0)
         continue; // BE veya kârdaki takip eden SL

      double tickSize  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tickValue = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
      if(tickValue <= 0.0)
         tickValue = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);

      if(tickSize > 0.0 && tickValue > 0.0)
         totalRiskUsd += (riskDist / tickSize) * tickValue * vol;
     }

   return (totalRiskUsd / baseCapital) * 100.0;
  }

//+------------------------------------------------------------------+
//| MQL5 Yerel Ekonomik Takvim Haber Filtresi                        |
//+------------------------------------------------------------------+
bool IsBlockedByNews()
  {
   if(!InpUseNewsFilter || g_isTester)
      return false;

   if(ArraySize(g_watchedCurrencies) == 0)
      return false;

   datetime now = TimeCurrent();
   if(g_lastNewsCheck > 0 && (now - g_lastNewsCheck) < 60)
      return g_newsBlocked;

   g_lastNewsCheck   = now;
   g_newsBlocked     = false;
   g_newsBlockReason = "";

   datetime fromTime = now - (datetime)(MathMax(0, InpNewsMinsAfter) * 60);
   datetime toTime   = now + (datetime)(MathMax(0, InpNewsMinsBefore) * 60);

   MqlCalendarValue values[];
   ResetLastError();
   int count = CalendarValueHistory(values, fromTime, toTime);
   if(count <= 0)
      return false;

   for(int i = 0; i < count; i++)
     {
      MqlCalendarEvent ev;
      if(!CalendarEventById(values[i].event_id, ev))
         continue;
      if(ev.importance != CALENDAR_IMPORTANCE_HIGH)
         continue;

      MqlCalendarCountry country;
      if(!CalendarCountryById(ev.country_id, country))
         continue;

      if(IsCurrencyWatched(country.currency))
        {
         g_newsBlocked     = true;
         g_newsBlockReason = country.currency + ": " + ev.name;
         break;
        }
     }

   return g_newsBlocked;
  }

//+------------------------------------------------------------------+
//| Grafik Üstü Canlı Prop Durum Paneli                              |
//+------------------------------------------------------------------+
void UpdateDashboard(const MqlDateTime &dt)
  {
   if(!InpShowDashboard)
      return;
   if(g_isTester && !(bool)MQLInfoInteger(MQL_VISUAL_MODE))
      return;

   datetime now = TimeCurrent();
   if(g_lastDashboardUpdate > 0 && (now - g_lastDashboardUpdate) < 1)
      return;
   g_lastDashboardUpdate = now;

   double dailyPLPct = 0.0, dailyLossPct = 0.0, totalDDPct = 0.0, ddRefBase = 0.0;
   ComputePropMetrics(dailyPLPct, dailyLossPct, totalDDPct, ddRefBase);

   string statusText = "AKTİF (İŞLEME HAZIR)";
   if(g_propTotalLocked)
      statusText = "KİLİTLİ — TOPLAM DD KILL-SWITCH";
   else if(g_propDailyHardLocked)
      statusText = "KİLİTLİ — GÜNLÜK ACİL KILL-SWITCH";
   else if(g_propDailySoftLocked)
      statusText = "DURAKLATILDI — GÜNLÜK YUMUŞAK LİMİT";
   else if(g_propDailyProfitLocked)
      statusText = "TAMAMLANDI — GÜNLÜK KÂR TAVANI";
   else if(g_newsBlocked)
      statusText = "HABER ENGELİ (" + g_newsBlockReason + ")";

   string ddModeStr   = (InpPropDDMode == PROP_DD_TRAILING) ? "Trailing HWM" : "Statik";
   string slModeStr   = InpUseATR_SL
                        ? ("ATR x" + DoubleToString(InpMinATRMult, 2) + (InpUseMinSLPipFloor ? (" + Min " + DoubleToString(InpMinSLPips, 1) + "p Taban") : ""))
                        : ("Sabit " + DoubleToString(InpMinSLPips, 1) + "-" + DoubleToString(InpMaxSLPips, 1) + "p");
   string eodStr      = StringFormat("%02d:%02d", GetActiveEODMinutes(dt) / 60, GetActiveEODMinutes(dt) % 60);
   string effRiskStr  = DoubleToString(GetEffectiveRiskPercent(), 2) + "%";
   string openRiskStr = DoubleToString(GetAccountOpenRiskPct(), 2) + "%";

   string text = "=== SMC V5.30 PROP EDITION (" + _Symbol + " M" + IntegerToString(g_signalBarSec / 60) + ") ===\n"
               + "Durum      : " + statusText + "\n"
               + "Günlük P/L : " + (dailyPLPct >= 0.0 ? "+" : "") + DoubleToString(dailyPLPct, 2)
               + "%  | Yumuşak: -" + DoubleToString(InpPropDailySoftLossPct, 1)
               + "% | Kill: -" + DoubleToString(InpPropDailyHardLossPct, 1) + "%\n"
               + "Toplam DD  : -" + DoubleToString(totalDDPct, 2) + "% (" + ddModeStr
               + " / Limit: -" + DoubleToString(InpPropMaxTotalDDPct, 1) + "%)\n"
               + "Etkin Risk : " + effRiskStr + " (Baz: " + DoubleToString(InpRiskPercent, 2)
               + "%) | Açık Risk: " + openRiskStr + " | Pozisyon: " + IntegerToString(CountAccountPositions()) + "\n"
               + "SL Modeli  : " + slModeStr + " | EOD: " + (InpCloseEOD ? eodStr : "Kapalı") + "\n"
               + "Haber Filt.: " + (InpUseNewsFilter ? (g_isTester ? "Canlıda Aktif (Tester'da Pasif)" : (g_newsBlocked ? ("ENGEL: " + g_newsBlockReason) : "Temiz")) : "Kapalı");

   Comment(text);
  }

//+------------------------------------------------------------------+
//| Spread Kontrolü (ATR Oransal + Sabit Point)                      |
//+------------------------------------------------------------------+
bool IsSpreadAcceptable(double atr1)
  {
   double spreadPoints = (double)SymbolInfoInteger(_Symbol, SYMBOL_SPREAD);

   if(InpMaxSpreadPoints > 0 && spreadPoints > (double)InpMaxSpreadPoints)
      return false;

   if(InpMaxSpreadATR > 0.0 && atr1 > 0.0)
     {
      double spreadPrice = spreadPoints * _Point;
      if(spreadPrice > (atr1 * InpMaxSpreadATR))
         return false;
     }

   return true;
  }

//+------------------------------------------------------------------+
//| Expert tick function                                             |
//+------------------------------------------------------------------+
void OnTick()
  {
   MqlDateTime dt;
   TimeCurrent(dt);

// 0. Prop Firm Kalkanı (Günlük/Toplam DD takibi ve Kill-Switch)
   UpdateAndCheckPropGuard(dt);

// 1. Açık pozisyon yönetimi (her tick)
   ManageOpenPositions(dt);

// 1b. Canlı Prop Durum Paneli
   UpdateDashboard(dt);

   int botPositions = CountBotPositions();
   if(botPositions == 0 && ArraySize(g_posStates) > 0)
      ArrayResize(g_posStates, 0);

// 2. Yeni sinyal mumu kontrolü
   datetime currentBarTime = iTime(_Symbol, g_signalTF, 0);
   if(currentBarTime <= 0 || currentBarTime == g_lastProcessedBar)
      return;

   if(!IsPropEntryAllowed())
     {
      g_lastProcessedBar = currentBarTime;
      return;
     }

   if(IsEntryTimeBlocked(currentBarTime))
     {
      g_lastProcessedBar = currentBarTime;
      return;
     }

   if(InpOnePositionAtATime && botPositions > 0)
     {
      g_lastProcessedBar = currentBarTime;
      return;
     }

   if(InpUsePropGuard)
     {
      if(InpMaxAccountPositions > 0 && CountAccountPositions() >= InpMaxAccountPositions)
        {
         DebugLog("Hesap geneli maks. pozisyon sınırına ulaşıldı.");
         g_lastProcessedBar = currentBarTime;
         return;
        }

      double nextRisk = GetEffectiveRiskPercent();
      if(InpMaxAccountOpenRiskPct > 0.0 && (GetAccountOpenRiskPct() + nextRisk) > (InpMaxAccountOpenRiskPct + 1e-6))
        {
         DebugLog("Hesap geneli maks. açık risk sınırı aşılacağı için atlandı.");
         g_lastProcessedBar = currentBarTime;
         return;
        }
     }

   if(IsBlockedByNews())
     {
      DebugLog("Yüksek önemli haber engeli: " + g_newsBlockReason);
      g_lastProcessedBar = currentBarTime;
      return;
     }

   int lookback = MathMax(5, InpLiquidityLookback);
   int memBars  = MathMax(2, InpSweepMemoryBars);
   int minBars  = 10;
   if(InpLiquidityMode == LIQ_ROLLING_SWING)
     {
      if(InpEntryMode == ENTRY_SWEEP_STATEFUL_FVG)
         minBars = lookback + memBars + 4;
      else
         minBars = lookback + ((InpEntryMode == ENTRY_SWEEP_PLUS_FVG) ? 5 : 4);
     }
   if(Bars(_Symbol, g_signalTF) < minBars)
      return;

   double atr1 = GetClosedIndicatorValue(g_atrHandle, 1);
   if(atr1 <= 0.0)
      return;

// 3. Spread kontrolü: taze mumda bekle, gecikmişse mumu atla
   if(!IsSpreadAcceptable(atr1))
     {
      if((TimeCurrent() - currentBarTime) > InpSpreadRetrySec)
        {
         DebugLog("Spread yüksek kaldığı için mum atlandı.");
         g_lastProcessedBar = currentBarTime;
        }
      return;
     }

   g_lastProcessedBar = currentBarTime;

// 4. Likidite seviyeleri ve Çok Mumlu Sweep Hafızası
   double structHigh       = 0.0;
   double structLow        = 0.0;
   bool   highSwept        = false;
   bool   lowSwept         = false;
   double sweepExtremeHigh = 0.0;
   double sweepExtremeLow  = DBL_MAX;
   string sessionTag       = "Swing";
   int    activeSession    = 0; // 0: Swing, 1: LDN, 2: NY
   datetime bar1Time       = iTime(_Symbol, g_signalTF, 1);
   if(bar1Time <= 0)
      return;

   if(InpLiquidityMode == LIQ_ROLLING_SWING)
     {
      int startBar = 2;
      if(InpEntryMode == ENTRY_SWEEP_STATEFUL_FVG)
         startBar = memBars + 1;
      else if(InpEntryMode == ENTRY_SWEEP_PLUS_FVG)
         startBar = 3;

      int hiIdx = iHighest(_Symbol, g_signalTF, MODE_HIGH, lookback, startBar);
      int loIdx = iLowest(_Symbol, g_signalTF, MODE_LOW, lookback, startBar);
      if(hiIdx < 0 || loIdx < 0)
         return;

      structHigh = iHigh(_Symbol, g_signalTF, hiIdx);
      structLow  = iLow(_Symbol, g_signalTF, loIdx);

      if(InpEntryMode == ENTRY_SWEEP_STATEFUL_FVG)
        {
         for(int k = memBars; k >= 1; k--)
           {
            UpdateSweepStateFromBar(iHigh(_Symbol, g_signalTF, k),
                                    iLow(_Symbol, g_signalTF, k),
                                    structHigh, structLow,
                                    highSwept, sweepExtremeHigh,
                                    lowSwept, sweepExtremeLow);
           }
        }
     }
   else
     {
      datetime sweepBarTime = (InpEntryMode == ENTRY_SWEEP_PLUS_FVG)
                              ? iTime(_Symbol, g_signalTF, 2)
                              : bar1Time;
      if(sweepBarTime <= 0)
         return;

      MqlDateTime bar1Dt;
      TimeToStruct(bar1Time, bar1Dt);
      MqlDateTime dayDt = bar1Dt;
      dayDt.hour = 0;
      dayDt.min  = 0;
      dayDt.sec  = 0;
      datetime dayStart = StructToTime(dayDt);

      ResetSessionCountersIfNewDay(dayStart);

      datetime kzStart       = 0;
      datetime lastSessTrade = 0;

      if(InpUseLondonKillzone && IsHourInWindow(bar1Dt.hour, InpLondonStartHour, InpLondonEndHour))
        {
         if(g_ldnTradesToday >= InpMaxTradesPerSession)
            return;
         if(!GetSessionRange(dayStart, InpAsiaStartHour, InpAsiaEndHour, sweepBarTime, structHigh, structLow))
            return;
         sessionTag    = "LDN";
         activeSession = 1;
         kzStart       = GetKillzoneStartTime(dayStart, bar1Dt.hour, InpLondonStartHour, InpLondonEndHour);
         lastSessTrade = g_ldnLastTradeTime;
        }
      else if(InpUseNYKillzone && IsHourInWindow(bar1Dt.hour, InpNYStartHour, InpNYEndHour))
        {
         if(g_nyTradesToday >= InpMaxTradesPerSession)
            return;
         if(!GetSessionRange(dayStart, InpNYRefStartHour, InpNYRefEndHour, sweepBarTime, structHigh, structLow))
            return;
         sessionTag    = "NY";
         activeSession = 2;
         kzStart       = GetKillzoneStartTime(dayStart, bar1Dt.hour, InpNYStartHour, InpNYEndHour);
         lastSessTrade = g_nyLastTradeTime;
        }
      else
        {
         return;
        }

      if(InpEntryMode == ENTRY_SWEEP_STATEFUL_FVG)
        {
         datetime scanFrom = (lastSessTrade > 0 && (lastSessTrade + (datetime)g_signalBarSec) > kzStart)
                             ? (lastSessTrade + (datetime)g_signalBarSec)
                             : kzStart;
         ScanKillzoneSweepState(scanFrom, bar1Time, structHigh, structLow,
                                highSwept, sweepExtremeHigh, lowSwept, sweepExtremeLow);
        }
     }

   double minSL = 0.0, maxSL = 0.0, slBuffer = 0.0;
   if(!GetSLParameters(atr1, minSL, maxSL, slBuffer))
      return;

   bool openedSell = false;
   bool openedBuy  = false;

   if(InpAllowSell)
      openedSell = EvaluateDirection(false, sessionTag, currentBarTime,
                                     structHigh, structLow,
                                     highSwept, sweepExtremeHigh, lowSwept, sweepExtremeLow,
                                     atr1, minSL, maxSL, slBuffer);

   if(InpAllowBuy && (!InpOnePositionAtATime || !openedSell))
      openedBuy = EvaluateDirection(true, sessionTag, currentBarTime,
                                    structHigh, structLow,
                                    highSwept, sweepExtremeHigh, lowSwept, sweepExtremeLow,
                                    atr1, minSL, maxSL, slBuffer);

   if(InpLiquidityMode == LIQ_SESSION_RANGE && (openedSell || openedBuy))
     {
      int openedCount = (openedSell ? 1 : 0) + (openedBuy ? 1 : 0);
      if(activeSession == 1)
        {
         g_ldnTradesToday  += openedCount;
         g_ldnLastTradeTime = bar1Time;
        }
      else if(activeSession == 2)
        {
         g_nyTradesToday  += openedCount;
         g_nyLastTradeTime = bar1Time;
        }
     }
  }

//+------------------------------------------------------------------+
//| Yön Bazlı Sweep + Kalite + Filtre Değerlendirmesi                |
//+------------------------------------------------------------------+
bool EvaluateDirection(bool isBuy, string sessionTag, datetime currentBarTime,
                       double structHigh, double structLow,
                       bool highSwept, double sweepExtremeHigh,
                       bool lowSwept, double sweepExtremeLow,
                       double atr1, double minSL, double maxSL, double slBuffer)
  {
   long     cooldownSec = (long)MathMax(1, InpSweepCooldownBars) * (long)g_signalBarSec;
   datetime lastSweep   = isBuy ? g_lastLowSweep : g_lastHighSweep;
   if((currentBarTime - lastSweep) < cooldownSec)
      return false;

   double open1  = iOpen(_Symbol, g_signalTF, 1);
   double high1  = iHigh(_Symbol, g_signalTF, 1);
   double low1   = iLow(_Symbol, g_signalTF, 1);
   double close1 = iClose(_Symbol, g_signalTF, 1);

   double slAnchor  = 0.0;
   bool   patternOk = false;
   double dispBody  = MathAbs(close1 - open1);

   if(InpEntryMode == ENTRY_SWEEP_STATEFUL_FVG)
     {
      double open2  = iOpen(_Symbol, g_signalTF, 2);
      double close2 = iClose(_Symbol, g_signalTF, 2);
      double high3  = iHigh(_Symbol, g_signalTF, 3);
      double low3   = iLow(_Symbol, g_signalTF, 3);

      if(isBuy)
        {
         patternOk = (lowSwept && sweepExtremeLow < DBL_MAX &&
                      (high3 < low1) && (close2 > open2 && close1 > open1));
         slAnchor  = sweepExtremeLow;
        }
      else
        {
         patternOk = (highSwept && sweepExtremeHigh > 0.0 &&
                      (low3 > high1) && (close2 < open2 && close1 < open1));
         slAnchor  = sweepExtremeHigh;
        }

      dispBody = MathMax(dispBody, MathAbs(close2 - open2));
     }
   else if(InpEntryMode == ENTRY_SWEEP_DISPLACEMENT)
     {
      if(isBuy)
        {
         patternOk = (low1 < structLow && close1 > structLow && close1 > open1);
         slAnchor  = low1;
        }
      else
        {
         patternOk = (high1 > structHigh && close1 < structHigh && close1 < open1);
         slAnchor  = high1;
        }
     }
   else // ENTRY_SWEEP_PLUS_FVG (Bar 2 sweep, Bar 1-3 gerçek FVG)
     {
      double open2  = iOpen(_Symbol, g_signalTF, 2);
      double high2  = iHigh(_Symbol, g_signalTF, 2);
      double low2   = iLow(_Symbol, g_signalTF, 2);
      double close2 = iClose(_Symbol, g_signalTF, 2);
      double high3  = iHigh(_Symbol, g_signalTF, 3);
      double low3   = iLow(_Symbol, g_signalTF, 3);

      if(isBuy)
        {
         bool swept  = (low2 < structLow);
         bool backIn = (close1 > structLow && close1 > open1);
         bool fvgOk  = (high3 < low1);
         patternOk   = (swept && backIn && fvgOk);
         slAnchor    = MathMin(low1, low2);
         if(close2 > open2)
            dispBody = MathMax(dispBody, MathAbs(close2 - open2));
        }
      else
        {
         bool swept  = (high2 > structHigh);
         bool backIn = (close1 < structHigh && close1 < open1);
         bool fvgOk  = (low3 > high1);
         patternOk   = (swept && backIn && fvgOk);
         slAnchor    = MathMax(high1, high2);
         if(close2 < open2)
            dispBody = MathMax(dispBody, MathAbs(close2 - open2));
        }
     }

   if(!patternOk)
      return false;

// Displacement gövde şartı
   if(InpMinBodyATR > 0.0 && dispBody < (atr1 * InpMinBodyATR))
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: Gövde ATR altında.");
      return false;
     }

// Kapanış kalitesi (sadece tek mum modunda)
   if(InpEntryMode == ENTRY_SWEEP_DISPLACEMENT && InpMinClosePosPct > 0.0)
     {
      double range1 = high1 - low1;
      if(range1 <= 0.0)
         return false;

      double closePos = isBuy ? ((close1 - low1) / range1) : ((high1 - close1) / range1);
      if(closePos < InpMinClosePosPct)
        {
         DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: Kapanış konumu zayıf.");
         return false;
        }
     }

   if(!CheckHTFTrend(isBuy))
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: HTF trend uyumsuz.");
      return false;
     }

   if(!PassExtensionFilter(isBuy))
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: HTF EMA aşırı uzama.");
      return false;
     }

   if(!IsVWAPAligned(isBuy, close1))
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: VWAP uyumsuz.");
      return false;
     }

   if(ExecuteTrade(isBuy, sessionTag, slAnchor, minSL, maxSL, slBuffer))
     {
      if(isBuy)
         g_lastLowSweep = currentBarTime;
      else
         g_lastHighSweep = currentBarTime;
      return true;
     }

   return false;
  }

//+------------------------------------------------------------------+
//| Emir Doğrulama ve Pozisyon Açılışı                               |
//+------------------------------------------------------------------+
bool ExecuteTrade(bool isBuy, string sessionTag, double slAnchor, double minSL, double maxSL, double slBuffer)
  {
   double entryPrice = isBuy ? SymbolInfoDouble(_Symbol, SYMBOL_ASK)
                             : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double slPrice    = isBuy ? NormalizeDouble(slAnchor - slBuffer, _Digits)
                             : NormalizeDouble(slAnchor + slBuffer, _Digits);
   double slDist     = isBuy ? (entryPrice - slPrice) : (slPrice - entryPrice);

   if(slDist <= 0.0 || slDist < minSL || slDist > maxSL)
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: SL mesafesi sınır dışında.");
      return false;
     }

   double tpDist    = slDist * InpRiskReward;
   double stopLevel = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
   if(slDist < stopLevel || tpDist < stopLevel)
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: Broker stopLevel ihlali.");
      return false;
     }

   double tpPrice = isBuy ? NormalizeDouble(entryPrice + tpDist, _Digits)
                          : NormalizeDouble(entryPrice - tpDist, _Digits);

   double lot = CalculateLotSize(slDist);
   if(lot <= 0.0)
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: Lot 0 (min lot riski aşıyor).");
      return false;
     }

   ENUM_ORDER_TYPE orderType = isBuy ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(!HasEnoughMargin(orderType, lot, entryPrice))
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " reddedildi: Yetersiz serbest marj.");
      return false;
     }

   string comment = InpUseBlankComment ? "" : ("SMC_V5_" + sessionTag + (isBuy ? "_Buy" : "_Sell"));
   bool sent = isBuy
               ? trade.Buy(lot, _Symbol, entryPrice, slPrice, tpPrice, comment)
               : trade.Sell(lot, _Symbol, entryPrice, slPrice, tpPrice, comment);

   if(!sent)
     {
      DebugLog((isBuy ? "Buy" : "Sell") + " emir hatası: " + IntegerToString(trade.ResultRetcode()));
      return false;
     }

   RegisterNewPositionRisk(slDist);
   return true;
  }

//+------------------------------------------------------------------+
//| Simetrik HTF EMA Trend Filtresi                                  |
//+------------------------------------------------------------------+
bool CheckHTFTrend(bool isBuy)
  {
   if(!InpUseHTFTrend)
      return true;

   if(g_htfEmaHandle == INVALID_HANDLE)
      return false;

   int slopeBars = InpUseHTFSlope ? MathMax(1, InpHTFSlopeBars) : 0;
   int needed    = slopeBars + 1;

   double emaBuf[];
   ArraySetAsSeries(emaBuf, true);
   if(CopyBuffer(g_htfEmaHandle, 0, 1, needed, emaBuf) < needed)
      return false;

   double htfClose1 = iClose(_Symbol, g_htfTF, 1);
   if(htfClose1 <= 0.0)
      return false;

   bool priceOk = isBuy ? (htfClose1 > emaBuf[0]) : (htfClose1 < emaBuf[0]);
   if(!priceOk)
      return false;

   if(InpUseHTFSlope)
     {
      bool slopeOk = isBuy ? (emaBuf[0] > emaBuf[slopeBars]) : (emaBuf[0] < emaBuf[slopeBars]);
      if(!slopeOk)
         return false;
     }

   return true;
  }

//+------------------------------------------------------------------+
//| ATR-Normalize HTF EMA Aşırı Uzama Filtresi                       |
//+------------------------------------------------------------------+
bool PassExtensionFilter(bool isBuy)
  {
   if(!InpUseExtensionFilter)
      return true;

   double extEma = GetClosedIndicatorValue(g_extEmaHandle, 1);
   double htfAtr = GetClosedIndicatorValue(g_htfAtrHandle, 1);
   double htfC1  = iClose(_Symbol, g_htfTF, 1);

   if(extEma <= 0.0 || htfAtr <= 0.0 || htfC1 <= 0.0)
      return false;

   double distATR = isBuy ? ((htfC1 - extEma) / htfAtr)
                          : ((extEma - htfC1) / htfAtr);

   return (distATR <= InpMaxExtATR);
  }

//+------------------------------------------------------------------+
//| Zaman Dilimine Uyumlu VWAP Hesaplama ve Trend Uyumu              |
//+------------------------------------------------------------------+
bool IsVWAPAligned(bool isBuy, double closedPrice)
  {
   if(!InpUseVWAPFilter)
      return true;

   datetime bar1Time = iTime(_Symbol, g_signalTF, 1);
   if(bar1Time <= 0)
      return false;

   MqlDateTime barDt;
   TimeToStruct(bar1Time, barDt);
   barDt.hour = 0;
   barDt.min  = 0;
   barDt.sec  = 0;
   datetime anchorTime = StructToTime(barDt);

   if(InpVWAPMode == VWAP_WEEKLY)
     {
      int daysSinceMonday = (barDt.day_of_week == 0) ? 6 : (barDt.day_of_week - 1);
      anchorTime -= (daysSinceMonday * 86400);
     }

   int startShift = iBarShift(_Symbol, g_signalTF, anchorTime, false);
   if(startShift < 1)
      return false;

   MqlRates rates[];
   int copied = CopyRates(_Symbol, g_signalTF, 1, startShift, rates);
   if(copied <= 0)
      return false;

   double sumTPV = 0.0;
   double sumVol = 0.0;

   for(int i = 0; i < copied; i++)
     {
      double tp  = (rates[i].high + rates[i].low + rates[i].close) / 3.0;
      double vol = (rates[i].tick_volume > 0) ? (double)rates[i].tick_volume : 1.0;
      sumTPV += tp * vol;
      sumVol += vol;
     }

   if(sumVol <= 0.0)
      return false;

   double vwap = sumTPV / sumVol;
   return isBuy ? (closedPrice > vwap) : (closedPrice < vwap);
  }

//+------------------------------------------------------------------+
//| ATR veya Pip Tabanlı SL/Buffer Parametreleri                     |
//+------------------------------------------------------------------+
bool GetSLParameters(double atrVal, double &minSL, double &maxSL, double &slBuffer)
  {
   double pipSize = GetPipSize();

   if(!InpUseATR_SL)
     {
      minSL    = InpMinSLPips * pipSize;
      maxSL    = InpMaxSLPips * pipSize;
      slBuffer = InpSLBufferPips * pipSize;
      return true;
     }

   if(atrVal <= 0.0)
      return false;

   minSL    = atrVal * InpMinATRMult;
   if(InpUseMinSLPipFloor && InpMinSLPips > 0.0)
      minSL = MathMax(minSL, InpMinSLPips * pipSize);
   maxSL    = atrVal * InpMaxATRMult;
   slBuffer = atrVal * InpBufferATRMult;
   return true;
  }

//+------------------------------------------------------------------+
//| Dinamik Lot Hesaplama                                            |
//+------------------------------------------------------------------+
double CalculateLotSize(double slDistance)
  {
   double baseCapital = GetRiskCapitalBase();
   double riskPct     = GetEffectiveRiskPercent();
   double riskMoney   = baseCapital * (riskPct / 100.0);

   double tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tickValue <= 0.0)
      tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);

   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(tickValue <= 0.0 || tickSize <= 0.0 || slDistance <= 0.0 || riskMoney <= 0.0)
      return 0.0;

   double slTicks = slDistance / tickSize;
   double rawLot  = riskMoney / (slTicks * tickValue);

   return NormalizeLots(rawLot, false);
  }

//+------------------------------------------------------------------+
//| Marj Kontrolü                                                    |
//+------------------------------------------------------------------+
bool HasEnoughMargin(ENUM_ORDER_TYPE type, double lot, double price)
  {
   double margin = 0.0;
   if(!OrderCalcMargin(type, _Symbol, lot, price, margin))
      return false;

   double freeMargin = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   return (margin <= freeMargin * (InpMarginSafetyPct / 100.0));
  }

//+------------------------------------------------------------------+
//| Lot Normalizasyon Yardımcı Fonksiyonu                            |
//+------------------------------------------------------------------+
double NormalizeLots(double rawLot, bool clampToMin)
  {
   double minLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double lotStep = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);

   if(lotStep <= 0.0)
      return 0.0;

   int lotDigits = 0;
   while(lotDigits < 8 &&
         MathAbs(lotStep * MathPow(10, lotDigits) - MathRound(lotStep * MathPow(10, lotDigits))) > 1e-8)
      lotDigits++;

   double normLot = MathFloor(rawLot / lotStep + 1e-9) * lotStep;

   if(clampToMin)
      normLot = MathMax(minLot, MathMin(maxLot, normLot));
   else
     {
      if(normLot < minLot)
         return 0.0;
      if(normLot > maxLot)
         normLot = maxLot;
     }

   return NormalizeDouble(normLot, lotDigits);
  }

//+------------------------------------------------------------------+
//| Pozisyon Durum Takibi (Initial Risk & Partial TP)                |
//+------------------------------------------------------------------+
int FindPosStateIndex(long posId)
  {
   int sz = ArraySize(g_posStates);
   for(int i = 0; i < sz; i++)
     {
      if(g_posStates[i].posId == posId)
         return i;
     }
   return -1;
  }

void RegisterNewPositionRisk(double slDist)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(!PositionSelectByTicket(ticket))
         continue;

      if(PositionGetString(POSITION_SYMBOL) != _Symbol ||
         (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber)
         continue;

      long posId = PositionGetInteger(POSITION_IDENTIFIER);
      if(FindPosStateIndex(posId) < 0)
        {
         int sz = ArraySize(g_posStates);
         ArrayResize(g_posStates, sz + 1);
         g_posStates[sz].posId       = posId;
         g_posStates[sz].initialRisk = slDist;
         g_posStates[sz].partialDone = false;
        }
     }
  }

int GetOrRecoverPosStateIndex(long posId, double openPrice, double curTP)
  {
   int idx = FindPosStateIndex(posId);
   if(idx >= 0)
      return idx;

   double recoveredRisk = (curTP > 0.0 && InpRiskReward > 0.0)
                          ? (MathAbs(curTP - openPrice) / InpRiskReward)
                          : 0.0;
   if(recoveredRisk <= 0.0)
      return -1;

   int sz = ArraySize(g_posStates);
   ArrayResize(g_posStates, sz + 1);
   g_posStates[sz].posId       = posId;
   g_posStates[sz].initialRisk = recoveredRisk;
   g_posStates[sz].partialDone = false;
   return sz;
  }

//+------------------------------------------------------------------+
//| Açık Pozisyon Sayısı (Magic + Sembol)                            |
//+------------------------------------------------------------------+
int CountBotPositions()
  {
   int count = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(PositionSelectByTicket(ticket))
        {
         if(PositionGetString(POSITION_SYMBOL) == _Symbol &&
            (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagicNumber)
           {
            count++;
           }
        }
     }
   return count;
  }

//+------------------------------------------------------------------+
//| EOD, Zaman Durdurma, Kısmi TP ve BE Yönetimi                     |
//+------------------------------------------------------------------+
void ManageOpenPositions(const MqlDateTime &dt)
  {
   double stopLevel   = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
   double freezeLevel = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_FREEZE_LEVEL) * _Point;
   double minLot      = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   int    nowMins     = dt.hour * 60 + dt.min;
   int    eodMins     = GetActiveEODMinutes(dt);
   long   maxHoldSec  = (long)InpMaxHoldBars * (long)g_signalBarSec;

   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(!PositionSelectByTicket(ticket))
         continue;

      if(PositionGetString(POSITION_SYMBOL) != _Symbol ||
         (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber)
         continue;

      long     posId     = PositionGetInteger(POSITION_IDENTIFIER);
      long     posType   = PositionGetInteger(POSITION_TYPE);
      double   openPrice = PositionGetDouble(POSITION_PRICE_OPEN);
      double   curSL     = PositionGetDouble(POSITION_SL);
      double   curTP     = PositionGetDouble(POSITION_TP);
      double   volume    = PositionGetDouble(POSITION_VOLUME);
      datetime openTime  = (datetime)PositionGetInteger(POSITION_TIME);

      if(InpCloseEOD && nowMins >= eodMins)
        {
         trade.PositionClose(ticket);
         continue;
        }

      if(InpUseTimeStop && InpMaxHoldBars > 0 &&
         (TimeCurrent() - openTime) >= maxHoldSec)
        {
         trade.PositionClose(ticket);
         continue;
        }

      if(!InpUsePartialTP && !InpUseBreakeven)
         continue;

      int stateIdx = GetOrRecoverPosStateIndex(posId, openPrice, curTP);
      if(stateIdx < 0)
         continue;

      double initialRisk = g_posStates[stateIdx].initialRisk;
      if(initialRisk <= 0.0)
         continue;

      double curPrice = (posType == POSITION_TYPE_BUY)
                        ? SymbolInfoDouble(_Symbol, SYMBOL_BID)
                        : SymbolInfoDouble(_Symbol, SYMBOL_ASK);

      double profitDist = (posType == POSITION_TYPE_BUY)
                          ? (curPrice - openPrice)
                          : (openPrice - curPrice);

      double currentR = profitDist / initialRisk;

      if(InpUsePartialTP && !g_posStates[stateIdx].partialDone && currentR >= InpPartialTPR)
        {
         bool notFrozen = (freezeLevel == 0.0 ||
                           ((curSL == 0.0 || MathAbs(curPrice - curSL) > freezeLevel) &&
                            (curTP == 0.0 || MathAbs(curTP - curPrice) > freezeLevel)));
         if(notFrozen)
           {
            double closeLots = NormalizeLots(volume * (InpPartialClosePct / 100.0), false);
            double remLots   = NormalizeLots(volume - closeLots, false);

            if(closeLots >= minLot && remLots >= minLot)
              {
               if(trade.PositionClosePartial(ticket, closeLots))
                  g_posStates[stateIdx].partialDone = true;
              }
            else
              {
               g_posStates[stateIdx].partialDone = true;
              }
           }
        }

      if(InpUseBreakeven && currentR >= InpBreakevenR)
        {
         double buffer = InpBEBufferPoints * _Point;

         if(posType == POSITION_TYPE_BUY)
           {
            double bid     = SymbolInfoDouble(_Symbol, SYMBOL_BID);
            double beLevel = NormalizeDouble(openPrice + buffer, _Digits);

            if((curSL < beLevel) && ((bid - beLevel) >= stopLevel) &&
               (freezeLevel == 0.0 || (bid - curSL) > freezeLevel))
               trade.PositionModify(ticket, beLevel, curTP);
           }
         else if(posType == POSITION_TYPE_SELL)
           {
            double ask     = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
            double beLevel = NormalizeDouble(openPrice - buffer, _Digits);

            if((curSL > beLevel || curSL == 0.0) && ((beLevel - ask) >= stopLevel) &&
               (freezeLevel == 0.0 || curSL == 0.0 || (curSL - ask) > freezeLevel))
               trade.PositionModify(ticket, beLevel, curTP);
           }
        }
     }
  }
//+------------------------------------------------------------------+
