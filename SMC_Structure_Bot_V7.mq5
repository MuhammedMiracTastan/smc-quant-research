//+------------------------------------------------------------------+
//|                                         SMC_Structure_Bot_V7.mq5 |
//|   V7.00 Hybrid Prop Edition (V6 Profiles + XAU M15 Sweep/1H-OB)  |
//|   Profiles: XAU M5 | XAU M15 Sweep T2 | XAU M15 1H-OB | NQ | FX  |
//|   Tarih / Saat: 2026-12-06 03:00 (+03:00)                        |
//+------------------------------------------------------------------+
#property copyright "Quant SMC Engine"
#property version   "7.00"

#include <Trade\Trade.mqh>
CTrade trade;

//=== ENUMS ===
enum ENUM_OPERATING_MODE
  {
   MODE_AUTO_FULL      = 0, // Tam Otomatik (Bot HTF + LTF kendisi yonetir)
   MODE_SEMI_AUTO_BIAS = 1, // Yari Otomatik (Manuel Yon + Otomatik LTF Giris)
   MODE_ALERT_MANUAL   = 2  // Sinyal & Onay Modu (Cizer + Uyarir, Tek Tikla Islem)
  };

enum ENUM_ASSET_PROFILE
  {
   PROFILE_AUTO_DETECT   = 0, // Otomatik Algila (XAU M5 / USTEC-NQ / FX)
   PROFILE_XAU_SNIPER    = 1, // Altin: M5 (H4 Bias + H1/Seans Sweep -> CHoCH+FVG)
   PROFILE_NQ_ORB        = 2, // Nasdaq: M15 (D1 Bias + 16:30 ORB Kirilim)
   PROFILE_FX_SWEEP      = 3, // FX: M15 (H4 ADX/EMA Rejim Kapili Killzone Sweep)
   PROFILE_XAU_M15_SWEEP = 4, // Altin M15: Sweep+MSS+FVG Edge T2 + Ind 1.5R (4H Strict)
   PROFILE_XAU_M15_H1OB  = 5  // Altin M15: 1H OB + 4H&1H Strict + LTF CHoCH
  };

enum ENUM_MANUAL_BIAS
  {
   BIAS_PAUSE = 0, // DURAKLATILDI (Yeni Islem Yok)
   BIAS_LONG  = 1, // YALNIZCA ALIS (LONG ONLY)
   BIAS_SHORT = 2, // YALNIZCA SATIS (SHORT ONLY)
   BIAS_BOTH  = 3  // IKI YONLU (BOTH — Bot HTF Karari)
  };

enum ENUM_EXIT_STYLE
  {
   EXIT_PROFILE_DEFAULT = 0, // Profile Gore Otomatik (XAU: Trail | NQ/FX: Sabit R)
   EXIT_TRAIL_ATR       = 1, // BE + Dinamik ATR Trailing Stop (Sabit TP Yok)
   EXIT_FIXED_RR        = 2, // Sabit R:R Hedef TP
   EXIT_PARTIAL_TRAIL   = 3  // Kismi TP (%50 @ 1.5R) + BE + ATR Trail
  };

enum ENUM_EOD_MODE
  {
   EOD_PROFILE_AUTO = 0, // Profile Gore (XAU: Cuma Kapanis | NQ/FX: Gunluk EOD)
   EOD_ALWAYS_DAILY = 1, // Her Gun EOD Kapat (21:45 / Cuma 20:30)
   EOD_FRIDAY_ONLY  = 2  // Hafta Ici Tasir, Cuma 20:30 Kapat
  };

enum ENUM_RISK_BASE
  {
   RISK_BALANCE    = 0, // Bakiye (Balance)
   RISK_EQUITY     = 1, // Varlik (Equity)
   RISK_MIN_BAL_EQ = 2  // Min(Bakiye, Varlik) — Prop Guvenli
  };

enum ENUM_PROP_DD_MODE
  {
   PROP_DD_STATIC   = 0, // Statik DD (FTMO / FundedNext / 5ers)
   PROP_DD_TRAILING = 1  // Trailing DD (Zirve High-Water-Mark Takip)
  };

//=== 1. Calisma Modu, Profil ve Kontrol Paneli ===
input ENUM_OPERATING_MODE InpOperatingMode      = MODE_AUTO_FULL;      // Calisma Modu
input ENUM_ASSET_PROFILE  InpAssetProfile       = PROFILE_AUTO_DETECT; // Strateji Profili
input ENUM_MANUAL_BIAS    InpInitialBias        = BIAS_BOTH;           // Baslangic Yonu (Panelden Degisir)
input bool                InpManualOverridesHTF = true;                // Yari-Otomatikte Manuel Yon HTF'yi Ezer
input bool                InpShowPanel          = true;                // Grafikte Interaktif Kontrol Paneli Goster
input bool                InpSendPushAlerts     = false;               // Mobil Bildirim (Push) Gonder

//=== 2. Risk, Lot ve Cikis Yonetimi ===
input ENUM_RISK_BASE InpRiskBase          = RISK_MIN_BAL_EQ;      // Risk Sermaye Tabani
input double         InpRiskPercent       = 0.50;                 // Islem Basina Risk (%)
input ENUM_EXIT_STYLE InpExitStyle        = EXIT_PROFILE_DEFAULT; // Cikis Modeli
input double         InpRiskReward        = 2.00;                 // Sabit TP Hedefi (R)
input bool           InpUseBEOnFixedRR    = false;                // Sabit R:R Modunda da BE Kullan
input double         InpBETriggerR        = 1.00;                 // Basabas (BE) Tetikleme Seviyesi (R)
input int            InpBEBufferPoints    = 5;                    // BE Komisyon Tamponu (Point)
input double         InpTrailStartR       = 1.50;                 // ATR Trailing Baslangic (R)
input double         InpTrailATRMult      = 2.00;                 // ATR Trailing Mesafesi (ATR Carpani)
input double         InpPartialTPR        = 1.50;                 // Kismi Kar Alim Seviyesi (R)
input double         InpPartialClosePct   = 50.0;                 // Kapatilacak Kismi Oran (%)
input double         InpMarginSafetyPct   = 90.0;                 // Maks. Serbest Marj Kullanimi (%)

//=== 3. Spread, EOD ve Genel Ayarlar ===
input double         InpMaxSpreadATR      = 0.25;                 // Maks. Spread (Sinyal ATR Orani, 0=Kapali)
input int            InpMaxSpreadPoints   = 0;                    // Maks. Sabit Spread (Point, 0=Kapali)
input int            InpSpreadRetrySec    = 15;                   // Yuksek Spread Tekrar Deneme Limiti (sn)
input ENUM_EOD_MODE  InpEODMode           = EOD_PROFILE_AUTO;     // Gun Sonu / Hafta Sonu Kapanis Modu
input int            InpEODHour           = 21;                   // Gunluk EOD Saati (Sunucu)
input int            InpEODMin            = 45;                   // Gunluk EOD Dakikasi
input int            InpFridayEODHour     = 20;                   // Cuma Erken Kapanis Saati
input int            InpFridayEODMin      = 30;                   // Cuma Erken Kapanis Dakikasi
input int            InpNoNewEntryMin     = 45;                   // Kapanis Oncesi Yeni Giris Engeli (dk)
input bool           InpOnePositionAtTime = true;                 // Sembol Basina Tek Acik Islem/Emir
input ulong          InpMagicNumber       = 202770;               // Bot Kimlik Numarasi
input bool           InpUseBlankComment   = false;                // Emir Yorumunu Bos Birak (Prop Gizlilik)
input bool           InpDebugLogs         = false;                // Detayli Gunluk Kaydi

//=== 4. Profil Ozel Ince Ayarlari ===
input int            InpXauArmBars        = 12;                   // [XAU M5] Sweep Hafiza Suresi (M5 Mumu)
input int            InpXauLimitExpiry    = 6;                    // [XAU M5] FVG Limit Emir Omru (M5 Mumu)
input double         InpXauMinSLDollars   = 1.50;                 // [XAU M5] Min. SL Tabani ($)
input int            InpNqOrbHour         = 16;                   // [NQ M15] Acilis Araligi Saati (Sunucu)
input int            InpNqOrbMin          = 30;                   // [NQ M15] Acilis Araligi Dakikasi
input int            InpNqEndHour         = 18;                   // [NQ M15] Son Giris Saati
input int            InpNqEndMin          = 30;                   // [NQ M15] Son Giris Dakikasi
input double         InpNqMinSLPoints     = 20.0;                 // [NQ M15] Min. SL Tabani (Puan)
input double         InpFxMinSLPipsEUR    = 10.0;                 // [FX M15] EURUSD Min. SL (Pip)
input double         InpFxMinSLPipsOther  = 12.0;                 // [FX M15] Diger FX Min. SL (Pip)
input double         InpFxAdxThreshold    = 28.0;                 // [FX M15] H4 ADX Trend Kapisi Esigi

//=== 4b. XAU M15 V7 Profilleri ===
input int            InpM15EODHour        = 22;                   // [XAU M15 V7] Gunluk EOD Saati (Sunucu = 16:30 NY)
input int            InpM15EODMin         = 30;                   // [XAU M15 V7] Gunluk EOD Dakikasi
input double         InpSweepRR           = 2.00;                 // [M15 Sweep T2] Sabit TP Hedefi (R)
input int            InpSweepMaxHoldMin   = 0;                    // [M15 Sweep T2] Maks Tutma Suresi (dk, 0=Sadece EOD)
input int            InpSweepLimitBars    = 8;                    // [M15 Sweep T2] Limit Emir Omru (M15 Mumu)
input double         InpH1ObRR            = 3.00;                 // [M15 1H OB M1] Sabit TP Hedefi (R)
input int            InpH1ObMaxHoldMin    = 240;                  // [M15 1H OB M1] Maks Tutma Suresi (dk, 240=4 Saat)
input int            InpH1ObSwingLen      = 5;                    // [M15 1H OB M1] LTF Pivot Uzunlugu
input double         InpH1ObSlAtr         = 0.30;                 // [M15 1H OB M1] SL ATR Carpani
input bool           InpSkipBelowMinLot   = true;                 // [V7 M15] Min Lot (<0.01) Altinda Islemi Atla
input bool           InpLogSignalsCSV     = true;                 // [V7 M15] Sinyalleri MQL5\Files CSV'ye Yaz

//=== 5. Prop Firm Kalkani (FTMO / FundedNext / The5ers / Trailing) ===
input bool              InpUsePropGuard          = true;           // Prop Firm Koruma Kalkanini Aktif Et
input ENUM_PROP_DD_MODE InpPropDDMode            = PROP_DD_STATIC; // Toplam DD Modu (Statik / Trailing)
input double            InpPropInitialBalance    = 0.0;            // Statik Referans Bakiye (0 = Otomatik)
input double            InpPropDailySoftLossPct  = 2.0;            // Gunluk Yumusak Zarar Limiti (%)
input double            InpPropDailyHardLossPct  = 3.5;            // Gunluk Acil Kill-Switch (%)
input double            InpPropMaxTotalDDPct     = 7.5;            // Toplam Maks. DD Kill-Switch (%)
input double            InpPropDailyProfitCapPct = 0.0;            // Gunluk Kar Tavani (%, 0 = Kapali)
input bool              InpPropReduceRiskInDD    = true;           // Drawdown'da Riski Otomatik Kis
input double            InpPropDDTriggerPct      = 3.0;            // Risk Kisma Baslangic DD Esigi (%)
input double            InpPropRiskScaleFactor   = 0.5;            // DD Icinde Risk Carpani (0.5 = Yari Risk)
input int               InpMaxAccountPositions   = 2;              // Hesap Geneli Maks. Pozisyon (0 = Sinirsiz)
input double            InpMaxAccountOpenRiskPct = 1.5;            // Hesap Geneli Maks. Acik Risk (%)
input bool              InpPropCloseAllOnKill    = true;           // Kill-Switch'te Tum Bot Pozisyonlarini Kapat

//=== 6. Ekonomik Takvim Haber Filtresi (Canli / Demo — Ucretsiz Yerel MT5 Takvimi) ===
input bool   InpUseNewsFilter  = true; // Yuksek Onemli (Kirmizi) Haber Filtresi
input int    InpNewsMinsBefore = 15;   // Haber Oncesi Giris Engeli (dk)
input int    InpNewsMinsAfter  = 15;   // Haber Sonrasi Giris Engeli (dk)
input string InpNewsCurrencies = "";   // Izlenecek Para Birimleri (Bos = Otomatik)

//=== YAPILAR VE KURESEL DURUM ===
struct PosState
  {
   long   posId;
   double initialRisk;
   double maxFavPrice;
   bool   beDone;
   bool   partialDone;
  };

struct PendingSetup
  {
   bool     active;
   bool     isBuy;
   bool     isLimit;
   double   entryPrice;
   double   slPrice;
   double   tpPrice;
   datetime expiryTime;
   datetime signalTime;
   string   tag;
  };

ENUM_ASSET_PROFILE  g_activeProfile   = PROFILE_XAU_SNIPER;
ENUM_OPERATING_MODE g_opMode          = MODE_AUTO_FULL;
ENUM_MANUAL_BIAS    g_manualBias      = BIAS_BOTH;
ENUM_TIMEFRAMES     g_signalTF        = PERIOD_M5;
int                 g_signalBarSec    = 300;
bool                g_isTester        = false;
bool                g_isVisualTester  = false;

int                 g_sigAtrHandle    = INVALID_HANDLE;
int                 g_h4Ema50Handle   = INVALID_HANDLE;
int                 g_h4Ema200Handle  = INVALID_HANDLE;
int                 g_h4AdxHandle     = INVALID_HANDLE;
int                 g_d1Ema50Handle   = INVALID_HANDLE;
int                 g_h4Ema20Handle   = INVALID_HANDLE;
int                 g_h1Ema20Handle   = INVALID_HANDLE;
int                 g_h1Ema50Handle   = INVALID_HANDLE;

datetime            g_lastProcessedBar = 0;
datetime            g_sessionDay       = 0;
int                 g_ldnTradesToday   = 0;
int                 g_nyTradesToday    = 0;
int                 g_dayTradesToday   = 0;
datetime            g_v7LastBarTime    = 0;

// [XAU M5] POI Sweep Armed state
datetime            g_armedBullUntilTime = 0;
double              g_armedBullAnchor    = DBL_MAX;
datetime            g_armedBearUntilTime = 0;
double              g_armedBearAnchor    = 0.0;

// [Prop Guard]
double              g_propInitialBalance    = 0.0;
double              g_propHighWaterMark     = 0.0;
datetime            g_propDayDate           = 0;
double              g_propDayStartRef       = 0.0;
bool                g_propDailySoftLocked   = false;
bool                g_propDailyHardLocked   = false;
bool                g_propDailyProfitLocked = false;
bool                g_propTotalLocked       = false;

// [News & UI]
datetime            g_lastNewsCheck       = 0;
bool                g_newsBlocked         = false;
string              g_newsBlockReason     = "";
string              g_watchedCurrencies[];
PosState            g_posStates[];
PendingSetup        g_alertSetup;
bool                g_panelCreated        = false;
datetime            g_lastPanelUpdate     = 0;
string              g_htfStatusText       = "HTF: --";

#define UI_PREFIX   "SMCV7_UI_"
#define PREV_PREFIX "SMCV7_PREV_"

bool IsXauM15V7Profile()
  {
   return (g_activeProfile == PROFILE_XAU_M15_SWEEP || g_activeProfile == PROFILE_XAU_M15_H1OB);
  }

//+------------------------------------------------------------------+
void DebugLog(const string msg)
  {
   if(InpDebugLogs)
      Print("[SMC_V7] ", msg);
  }

//+------------------------------------------------------------------+
ENUM_ASSET_PROFILE ResolveProfile()
  {
   if(InpAssetProfile != PROFILE_AUTO_DETECT)
      return InpAssetProfile;

   string sym = _Symbol;
   StringToUpper(sym);

   if(StringFind(sym, "XAU") >= 0 || StringFind(sym, "GOLD") >= 0)
      return PROFILE_XAU_SNIPER;

   if(StringFind(sym, "US100") >= 0 || StringFind(sym, "NAS100") >= 0 ||
      StringFind(sym, "USTEC") >= 0 || StringFind(sym, "NDX") >= 0    ||
      StringFind(sym, "NQ") >= 0)
      return PROFILE_NQ_ORB;

   return PROFILE_FX_SWEEP;
  }

//+------------------------------------------------------------------+
ENUM_EXIT_STYLE ResolveExitStyle()
  {
   if(IsXauM15V7Profile())
      return EXIT_FIXED_RR;
   if(InpExitStyle != EXIT_PROFILE_DEFAULT)
      return InpExitStyle;
   if(g_activeProfile == PROFILE_XAU_SNIPER)
      return EXIT_TRAIL_ATR;
   return EXIT_FIXED_RR;
  }

//+------------------------------------------------------------------+
bool ShouldUseDailyEOD()
  {
   if(IsXauM15V7Profile())
      return true;
   if(InpEODMode == EOD_ALWAYS_DAILY)
      return true;
   if(InpEODMode == EOD_FRIDAY_ONLY)
      return false;
   return (g_activeProfile != PROFILE_XAU_SNIPER);
  }

//+------------------------------------------------------------------+
double GetPipSize()
  {
   string sym = _Symbol;
   StringToUpper(sym);
   if(StringFind(sym, "XAU") >= 0 || StringFind(sym, "GOLD") >= 0)
      return 0.10;
   if(StringFind(sym, "US100") >= 0 || StringFind(sym, "NAS100") >= 0 ||
      StringFind(sym, "USTEC") >= 0 || StringFind(sym, "NDX") >= 0    ||
      StringFind(sym, "NQ") >= 0    || StringFind(sym, "US30") >= 0)
      return 1.0;
   if(_Digits == 3 || _Digits == 5)
      return 10.0 * _Point;
   return _Point;
  }

//+------------------------------------------------------------------+
//| Prop & Panel Kalicilik Anahtarlari                               |
//+------------------------------------------------------------------+
string GetPropGVKey(const string suffix)
  {
   return "SMCV7P_" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + "_" + suffix;
  }

string GetSymGVKey(const string suffix)
  {
   return "SMCV7S_" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + "_" + _Symbol + "_" + suffix;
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

void SavePanelState()
  {
   if(g_isTester)
      return;
   GlobalVariableSet(GetSymGVKey("MODE"), (double)g_opMode);
   GlobalVariableSet(GetSymGVKey("BIAS"), (double)g_manualBias);
  }

void InitPropState()
  {
   double curBal = AccountInfoDouble(ACCOUNT_BALANCE);
   double curEq  = AccountInfoDouble(ACCOUNT_EQUITY);
   double curMax = MathMax(curBal, curEq);

   MqlDateTime nowDt;
   TimeCurrent(nowDt);
   nowDt.hour = 0; nowDt.min = 0; nowDt.sec = 0;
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
         double sInit = GlobalVariableGet(initKey);
         if(sInit > 0.0) g_propInitialBalance = sInit;
        }
      if(GlobalVariableCheck(hwmKey))
        {
         double sHwm = GlobalVariableGet(hwmKey);
         if(sHwm > g_propHighWaterMark) g_propHighWaterMark = sHwm;
        }
      if(GlobalVariableCheck(dayKey) && GlobalVariableCheck(refKey))
        {
         datetime sDay = (datetime)MathRound(GlobalVariableGet(dayKey));
         double   sRef = GlobalVariableGet(refKey);
         if(sDay == todayStart && sRef > 0.0) g_propDayStartRef = sRef;
        }
      if(GlobalVariableCheck(lockKey))
         g_propTotalLocked = (GlobalVariableGet(lockKey) > 0.5);

      if(GlobalVariableCheck(GetSymGVKey("MODE")))
        {
         int m = (int)MathRound(GlobalVariableGet(GetSymGVKey("MODE")));
         if(m >= MODE_AUTO_FULL && m <= MODE_ALERT_MANUAL)
            g_opMode = (ENUM_OPERATING_MODE)m;
        }
      if(GlobalVariableCheck(GetSymGVKey("BIAS")))
        {
         int b = (int)MathRound(GlobalVariableGet(GetSymGVKey("BIAS")));
         if(b >= BIAS_PAUSE && b <= BIAS_BOTH)
            g_manualBias = (ENUM_MANUAL_BIAS)b;
        }
      SavePropState();
     }
  }

//+------------------------------------------------------------------+
//| Yerel Ekonomik Takvim Haber Filtresi                             |
//+------------------------------------------------------------------+
void AddWatchedCurrency(string cur)
  {
   StringTrimLeft(cur);
   StringTrimRight(cur);
   StringToUpper(cur);
   if(StringLen(cur) < 3) return;
   int sz = ArraySize(g_watchedCurrencies);
   for(int i = 0; i < sz; i++)
      if(g_watchedCurrencies[i] == cur) return;
   ArrayResize(g_watchedCurrencies, sz + 1);
   g_watchedCurrencies[sz] = cur;
  }

void InitWatchedCurrencies()
  {
   ArrayResize(g_watchedCurrencies, 0);
   if(StringLen(InpNewsCurrencies) > 0)
     {
      string parts[];
      int c = StringSplit(InpNewsCurrencies, ',', parts);
      for(int i = 0; i < c; i++) AddWatchedCurrency(parts[i]);
      return;
     }
   string sym = _Symbol;
   StringToUpper(sym);
   if(StringFind(sym, "XAU") >= 0 || StringFind(sym, "GOLD") >= 0 ||
      StringFind(sym, "US100") >= 0 || StringFind(sym, "NAS100") >= 0 ||
      StringFind(sym, "USTEC") >= 0 || StringFind(sym, "NDX") >= 0 ||
      StringFind(sym, "NQ") >= 0 || StringFind(sym, "US30") >= 0)
     {
      AddWatchedCurrency("USD");
      return;
     }
   AddWatchedCurrency(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_BASE));
   AddWatchedCurrency(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT));
  }

bool IsCurrencyWatched(const string cur)
  {
   string u = cur;
   StringToUpper(u);
   int sz = ArraySize(g_watchedCurrencies);
   for(int i = 0; i < sz; i++)
      if(g_watchedCurrencies[i] == u) return true;
   return false;
  }

bool IsBlockedByNews()
  {
   if(!InpUseNewsFilter || g_isTester || ArraySize(g_watchedCurrencies) == 0)
      return false;

   datetime now = TimeCurrent();
   if(g_lastNewsCheck > 0 && (now - g_lastNewsCheck) < 60)
      return g_newsBlocked;

   g_lastNewsCheck   = now;
   g_newsBlocked     = false;
   g_newsBlockReason = "";

   datetime fromT = now - (datetime)(MathMax(0, InpNewsMinsAfter) * 60);
   datetime toT   = now + (datetime)(MathMax(0, InpNewsMinsBefore) * 60);
   MqlCalendarValue values[];
   if(CalendarValueHistory(values, fromT, toT) <= 0)
      return false;

   for(int i = 0; i < ArraySize(values); i++)
     {
      MqlCalendarEvent ev;
      if(!CalendarEventById(values[i].event_id, ev)) continue;
      if(ev.importance != CALENDAR_IMPORTANCE_HIGH) continue;
      MqlCalendarCountry country;
      if(!CalendarCountryById(ev.country_id, country)) continue;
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
//| OnInit / OnDeinit                                                |
//+------------------------------------------------------------------+
int OnInit()
  {
   if(InpRiskPercent <= 0.0 || InpRiskReward <= 0.0)
      return(INIT_PARAMETERS_INCORRECT);

   g_isTester       = (bool)MQLInfoInteger(MQL_TESTER);
   g_isVisualTester = (bool)MQLInfoInteger(MQL_VISUAL_MODE);
   g_opMode         = InpOperatingMode;
   g_manualBias     = InpInitialBias;
   g_activeProfile  = ResolveProfile();

   if(g_activeProfile == PROFILE_XAU_SNIPER)
      g_signalTF = PERIOD_M5;
   else
      g_signalTF = PERIOD_M15;

   g_signalBarSec = PeriodSeconds(g_signalTF);
   if(g_signalBarSec <= 0)
      return(INIT_PARAMETERS_INCORRECT);

   trade.SetExpertMagicNumber(InpMagicNumber);
   trade.SetDeviationInPoints(25);
   trade.SetTypeFillingBySymbol(_Symbol);

   ArrayResize(g_posStates, 0);
   g_alertSetup.active   = false;
   g_lastProcessedBar    = 0;
   g_sessionDay          = 0;
   g_ldnTradesToday      = 0;
   g_nyTradesToday       = 0;
   g_dayTradesToday      = 0;
   g_armedBullUntilTime  = 0;
   g_armedBearUntilTime  = 0;
   g_lastNewsCheck       = 0;
   g_newsBlocked         = false;
   g_lastPanelUpdate     = 0;

   InitWatchedCurrencies();
   InitPropState();

   g_sigAtrHandle   = iATR(_Symbol, g_signalTF, 14);
   g_h4Ema50Handle  = iMA(_Symbol, PERIOD_H4, 50, 0, MODE_EMA, PRICE_CLOSE);
   g_h4Ema200Handle = iMA(_Symbol, PERIOD_H4, 200, 0, MODE_EMA, PRICE_CLOSE);
   g_h4AdxHandle    = iADX(_Symbol, PERIOD_H4, 14);
   g_d1Ema50Handle  = iMA(_Symbol, PERIOD_D1, 50, 0, MODE_EMA, PRICE_CLOSE);
   g_h4Ema20Handle  = iMA(_Symbol, PERIOD_H4, 20, 0, MODE_EMA, PRICE_CLOSE);
   g_h1Ema20Handle  = iMA(_Symbol, PERIOD_H1, 20, 0, MODE_EMA, PRICE_CLOSE);
   g_h1Ema50Handle  = iMA(_Symbol, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE);

   if(g_sigAtrHandle == INVALID_HANDLE || g_h4Ema50Handle == INVALID_HANDLE ||
      g_h4Ema200Handle == INVALID_HANDLE || g_h4AdxHandle == INVALID_HANDLE ||
      g_d1Ema50Handle == INVALID_HANDLE || g_h4Ema20Handle == INVALID_HANDLE ||
      g_h1Ema20Handle == INVALID_HANDLE || g_h1Ema50Handle == INVALID_HANDLE)
     {
      Print("Gosterge tutamaclari baslatilamadi!");
      return(INIT_FAILED);
     }

   if(InpShowPanel && (!g_isTester || g_isVisualTester))
      CreatePanel();

   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   if(g_sigAtrHandle != INVALID_HANDLE)   IndicatorRelease(g_sigAtrHandle);
   if(g_h4Ema50Handle != INVALID_HANDLE)  IndicatorRelease(g_h4Ema50Handle);
   if(g_h4Ema200Handle != INVALID_HANDLE) IndicatorRelease(g_h4Ema200Handle);
   if(g_h4AdxHandle != INVALID_HANDLE)    IndicatorRelease(g_h4AdxHandle);
   if(g_d1Ema50Handle != INVALID_HANDLE)  IndicatorRelease(g_d1Ema50Handle);
   if(g_h4Ema20Handle != INVALID_HANDLE)  IndicatorRelease(g_h4Ema20Handle);
   if(g_h1Ema20Handle != INVALID_HANDLE)  IndicatorRelease(g_h1Ema20Handle);
   if(g_h1Ema50Handle != INVALID_HANDLE)  IndicatorRelease(g_h1Ema50Handle);

   ObjectsDeleteAll(0, UI_PREFIX);
   ObjectsDeleteAll(0, PREV_PREFIX);
   g_panelCreated = false;
  }

//+------------------------------------------------------------------+
//| Kapanmis Gosterge Okuma Yardimcilari                             |
//+------------------------------------------------------------------+
double GetBufVal(const int handle, const int bufIdx, const int shift)
  {
   if(handle == INVALID_HANDLE) return 0.0;
   double buf[];
   ArraySetAsSeries(buf, true);
   if(CopyBuffer(handle, bufIdx, shift, 1, buf) <= 0) return 0.0;
   return buf[0];
  }

bool IsHourInWindow(const int hour, const int startH, const int endH)
  {
   if(startH == endH) return false;
   if(startH < endH) return (hour >= startH && hour < endH);
   return (hour >= startH || hour < endH);
  }

bool GetRangeBetween(const ENUM_TIMEFRAMES tf, const datetime fromT, const datetime toT, double &hi, double &lo)
  {
   if(toT <= fromT) return false;
   MqlRates rates[];
   int copied = CopyRates(_Symbol, tf, fromT, toT - 1, rates);
   if(copied < 2) return false;
   hi = rates[0].high;
   lo = rates[0].low;
   for(int i = 1; i < copied; i++)
     {
      if(rates[i].high > hi) hi = rates[i].high;
      if(rates[i].low  < lo) lo = rates[i].low;
     }
   return (hi > lo);
  }

//+------------------------------------------------------------------+
//| EOD ve Zaman Kontrolleri                                         |
//+------------------------------------------------------------------+
bool IsEODReached(const MqlDateTime &dt)
  {
   int nowM = dt.hour * 60 + dt.min;
   if(IsXauM15V7Profile())
      return (nowM >= (InpM15EODHour * 60 + InpM15EODMin));
   if(dt.day_of_week == FRIDAY)
      return (nowM >= (InpFridayEODHour * 60 + InpFridayEODMin));
   if(ShouldUseDailyEOD())
      return (nowM >= (InpEODHour * 60 + InpEODMin));
   return false;
  }

bool IsNewEntryTimeBlocked(const datetime barTime)
  {
   MqlDateTime dt;
   TimeToStruct(barTime, dt);
   int nowM = dt.hour * 60 + dt.min;
   if(IsXauM15V7Profile())
     {
      int eodM = InpM15EODHour * 60 + InpM15EODMin;
      return (nowM >= eodM);
     }
   if(dt.day_of_week == FRIDAY)
     {
      int friBlock = MathMax(0, (InpFridayEODHour * 60 + InpFridayEODMin) - MathMax(0, InpNoNewEntryMin));
      if(nowM >= friBlock) return true;
     }
   else if(ShouldUseDailyEOD())
     {
      int dayBlock = MathMax(0, (InpEODHour * 60 + InpEODMin) - MathMax(0, InpNoNewEntryMin));
      if(nowM >= dayBlock) return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Prop Firm Kalkani ve Acik Risk Hesabi                            |
//+------------------------------------------------------------------+
double GetRiskCapitalBase()
  {
   double bal = AccountInfoDouble(ACCOUNT_BALANCE);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(InpRiskBase == RISK_EQUITY) return eq;
   if(InpRiskBase == RISK_MIN_BAL_EQ) return MathMin(bal, eq);
   return bal;
  }

double GetEffectiveRiskPercent()
  {
   double rPct = InpRiskPercent;
   if(InpUsePropGuard && InpPropReduceRiskInDD && InpPropDDTriggerPct > 0.0 && g_propHighWaterMark > 0.0)
     {
      double eq = AccountInfoDouble(ACCOUNT_EQUITY);
      double dd = (eq < g_propHighWaterMark) ? ((g_propHighWaterMark - eq) / g_propHighWaterMark * 100.0) : 0.0;
      if(dd >= InpPropDDTriggerPct)
         rPct *= MathMax(0.1, MathMin(1.0, InpPropRiskScaleFactor));
     }
   return rPct;
  }

void CloseAllBotTradesOnKill(const bool allSymbols)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(!PositionSelectByTicket(tk)) continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber) continue;
      if(!allSymbols && PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      trade.PositionClose(tk);
     }
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong tk = OrderGetTicket(i);
      if(!OrderSelect(tk)) continue;
      if((ulong)OrderGetInteger(ORDER_MAGIC) != InpMagicNumber) continue;
      if(!allSymbols && OrderGetString(ORDER_SYMBOL) != _Symbol) continue;
      trade.OrderDelete(tk);
     }
  }

void ComputePropMetrics(double &dailyPLPct, double &dailyLossPct, double &totalDDPct)
  {
   double bal = AccountInfoDouble(ACCOUNT_BALANCE);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   dailyPLPct   = (g_propDayStartRef > 0.0) ? ((eq - g_propDayStartRef) / g_propDayStartRef * 100.0) : 0.0;
   dailyLossPct = (dailyPLPct < 0.0) ? (-dailyPLPct) : 0.0;
   double ddRef = (InpPropDDMode == PROP_DD_TRAILING) ? g_propHighWaterMark : g_propInitialBalance;
   totalDDPct   = (ddRef > 0.0 && eq < ddRef) ? ((ddRef - eq) / ddRef * 100.0) : 0.0;
   double pk    = MathMax(bal, eq);
   if(pk > g_propHighWaterMark) g_propHighWaterMark = pk;
  }

void UpdateAndCheckPropGuard(const MqlDateTime &dt)
  {
   MqlDateTime d0 = dt;
   d0.hour = 0; d0.min = 0; d0.sec = 0;
   datetime todayStart = StructToTime(d0);

   double bal = AccountInfoDouble(ACCOUNT_BALANCE);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   double curMax = MathMax(bal, eq);
   bool changed = false;

   if(todayStart != g_propDayDate)
     {
      g_propDayDate           = todayStart;
      g_propDayStartRef       = curMax;
      g_propDailySoftLocked   = false;
      g_propDailyHardLocked   = false;
      g_propDailyProfitLocked = false;
      changed                 = true;
     }
   if(curMax > g_propHighWaterMark)
     {
      g_propHighWaterMark = curMax;
      changed             = true;
     }

   if(!InpUsePropGuard)
     {
      if(changed) SavePropState();
      return;
     }

   double dPL = 0.0, dLoss = 0.0, totDD = 0.0;
   ComputePropMetrics(dPL, dLoss, totDD);

   if(InpPropMaxTotalDDPct > 0.0 && totDD >= InpPropMaxTotalDDPct)
     {
      if(!g_propTotalLocked)
        {
         g_propTotalLocked = true;
         changed = true;
         Print("[PROP KILL] Toplam DD limiti asildi (-%", DoubleToString(totDD, 2), ").");
        }
      CloseAllBotTradesOnKill(InpPropCloseAllOnKill);
     }
   else if(InpPropDailyHardLossPct > 0.0 && dLoss >= InpPropDailyHardLossPct)
     {
      if(!g_propDailyHardLocked)
        {
         g_propDailyHardLocked = true;
         g_propDailySoftLocked = true;
         Print("[PROP KILL] Gunluk acil zarar limiti asildi (-%", DoubleToString(dLoss, 2), ").");
        }
      CloseAllBotTradesOnKill(InpPropCloseAllOnKill);
     }
   else if(InpPropDailySoftLossPct > 0.0 && dLoss >= InpPropDailySoftLossPct)
      g_propDailySoftLocked = true;

   if(InpPropDailyProfitCapPct > 0.0 && dPL >= InpPropDailyProfitCapPct)
      g_propDailyProfitLocked = true;

   if(changed) SavePropState();
  }

bool IsPropEntryAllowed()
  {
   if(!InpUsePropGuard) return true;
   return !(g_propTotalLocked || g_propDailyHardLocked || g_propDailySoftLocked || g_propDailyProfitLocked);
  }

double GetAccountOpenRiskPct()
  {
   double cap = GetRiskCapitalBase();
   if(cap <= 0.0) return 0.0;
   double totRisk = 0.0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(!PositionSelectByTicket(tk)) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      long pType = PositionGetInteger(POSITION_TYPE);
      double op  = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl  = PositionGetDouble(POSITION_SL);
      double vol = PositionGetDouble(POSITION_VOLUME);
      if(sl <= 0.0) { totRisk += cap * (InpRiskPercent / 100.0); continue; }
      double dist = (pType == POSITION_TYPE_BUY) ? (op - sl) : (sl - op);
      if(dist <= 0.0) continue;
      double tSz = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tVl = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
      if(tVl <= 0.0) tVl = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      if(tSz > 0.0 && tVl > 0.0) totRisk += (dist / tSz) * tVl * vol;
     }
   return (totRisk / cap) * 100.0;
  }

int CountSymbolBotPositions()
  {
   int cnt = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(PositionSelectByTicket(tk) &&
         PositionGetString(POSITION_SYMBOL) == _Symbol &&
         (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagicNumber)
         cnt++;
     }
   return cnt;
  }

int CountSymbolBotOrders()
  {
   int cnt = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong tk = OrderGetTicket(i);
      if(OrderSelect(tk) &&
         OrderGetString(ORDER_SYMBOL) == _Symbol &&
         (ulong)OrderGetInteger(ORDER_MAGIC) == InpMagicNumber)
         cnt++;
     }
   return cnt;
  }

//+------------------------------------------------------------------+
//| Lot, Marj, Spread Kontrolleri                                    |
//+------------------------------------------------------------------+
bool IsSpreadAcceptable(const double atr1)
  {
   double spPts = (double)SymbolInfoInteger(_Symbol, SYMBOL_SPREAD);
   if(InpMaxSpreadPoints > 0 && spPts > (double)InpMaxSpreadPoints)
      return false;
   if(InpMaxSpreadATR > 0.0 && atr1 > 0.0 && (spPts * _Point) > (atr1 * InpMaxSpreadATR))
      return false;
   return true;
  }

double NormalizeLots(const double rawLot)
  {
   double minLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double lotStep = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   if(lotStep <= 0.0) return 0.0;

   int lotDigits = 0;
   while(lotDigits < 8 && MathAbs(lotStep * MathPow(10, lotDigits) - MathRound(lotStep * MathPow(10, lotDigits))) > 1e-8)
      lotDigits++;

   double normLot = MathFloor(rawLot / lotStep + 1e-9) * lotStep;
   if(normLot < minLot)
      return 0.0;
   if(normLot > maxLot)
      normLot = maxLot;
   return NormalizeDouble(normLot, lotDigits);
  }

double CalculateLotSize(const double slDist)
  {
   double cap = GetRiskCapitalBase();
   double rPct = GetEffectiveRiskPercent();
   double money = cap * (rPct / 100.0);
   double tVal = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tVal <= 0.0) tVal = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   double tSz = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(tVal <= 0.0 || tSz <= 0.0 || slDist <= 0.0 || money <= 0.0) return 0.0;
   return NormalizeLots(money / ((slDist / tSz) * tVal));
  }

bool HasEnoughMargin(const ENUM_ORDER_TYPE type, const double lot, const double price)
  {
   double margin = 0.0;
   if(!OrderCalcMargin(type, _Symbol, lot, price, margin)) return false;
   return (margin <= AccountInfoDouble(ACCOUNT_MARGIN_FREE) * (InpMarginSafetyPct / 100.0));
  }

//+------------------------------------------------------------------+
//| Pozisyon Durum Takibi                                            |
//+------------------------------------------------------------------+
int FindPosStateIndex(const long posId)
  {
   for(int i = 0; i < ArraySize(g_posStates); i++)
      if(g_posStates[i].posId == posId) return i;
   return -1;
  }

int EnsurePosState(const long posId, const double openPx, const double curSL, const double curTP)
  {
   int idx = FindPosStateIndex(posId);
   if(idx >= 0) return idx;

   double riskD = (curSL > 0.0) ? MathAbs(openPx - curSL) : 0.0;
   if(riskD <= 0.0 && curTP > 0.0 && InpRiskReward > 0.0)
      riskD = MathAbs(curTP - openPx) / InpRiskReward;
   if(riskD <= 0.0) return -1;

   int sz = ArraySize(g_posStates);
   ArrayResize(g_posStates, sz + 1);
   g_posStates[sz].posId       = posId;
   g_posStates[sz].initialRisk = riskD;
   g_posStates[sz].maxFavPrice = openPx;
   g_posStates[sz].beDone      = false;
   g_posStates[sz].partialDone = false;
   return sz;
  }

//+------------------------------------------------------------------+
//| Emir / Kurulum Dagitim ve Onizleme Cizgileri                     |
//+------------------------------------------------------------------+
void DrawPreviewLines(const PendingSetup &setup)
  {
   if(g_isTester && !g_isVisualTester) return;
   ObjectsDeleteAll(0, PREV_PREFIX);
   if(!setup.active) return;

   color cEntry = setup.isBuy ? clrDodgerBlue : clrOrangeRed;
   string names[3]  = {PREV_PREFIX + "ENTRY", PREV_PREFIX + "SL", PREV_PREFIX + "TP"};
   double prices[3] = {setup.entryPrice, setup.slPrice, setup.tpPrice};
   color  cols[3]   = {cEntry, clrCrimson, clrLimeGreen};

   for(int i = 0; i < 3; i++)
     {
      if(prices[i] <= 0.0) continue;
      ObjectCreate(0, names[i], OBJ_HLINE, 0, 0, prices[i]);
      ObjectSetInteger(0, names[i], OBJPROP_COLOR, cols[i]);
      ObjectSetInteger(0, names[i], OBJPROP_STYLE, STYLE_DOT);
      ObjectSetInteger(0, names[i], OBJPROP_WIDTH, 1);
      ObjectSetInteger(0, names[i], OBJPROP_SELECTABLE, false);
     }
  }

void LogV7SignalCSV(const datetime sigBarTime, const bool isBuy, const double entryPx,
                    const double slPx, const double tpPx, const string profTag)
  {
   if(!InpLogSignalsCSV)
      return;
   string fn = "SMC_V7_signals_" + profTag + ".csv";
   int fh = FileOpen(fn, FILE_CSV | FILE_READ | FILE_WRITE | FILE_ANSI, ',');
   if(fh == INVALID_HANDLE)
      return;
   if(FileSize(fh) == 0)
      FileWrite(fh, "signal_bar_time", "dir", "entry", "sl", "tp", "profile");
   else
      FileSeek(fh, 0, SEEK_END);
   FileWrite(fh,
             TimeToString(sigBarTime, TIME_DATE | TIME_MINUTES),
             (isBuy ? 1 : -1),
             DoubleToString(entryPx, _Digits),
             DoubleToString(slPx, _Digits),
             DoubleToString(tpPx, _Digits),
             profTag);
   FileClose(fh);
  }

bool ExecuteSetupOrder(const PendingSetup &setup)
  {
   if(!setup.active) return false;

   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double stopLvl = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;

   bool   useLimit = setup.isLimit;
   double entryPx  = useLimit ? NormalizeDouble(setup.entryPrice, _Digits)
                              : NormalizeDouble(setup.isBuy ? ask : bid, _Digits);
   double slPx     = NormalizeDouble(setup.slPrice, _Digits);

   if(useLimit)
     {
      bool pastLimit = (setup.isBuy && entryPx > (ask - stopLvl)) ||
                       (!setup.isBuy && entryPx < (bid + stopLvl));
      if(pastLimit)
        {
         if(!IsXauM15V7Profile())
            return false;
         useLimit = false;
         entryPx  = NormalizeDouble(setup.isBuy ? ask : bid, _Digits);
         Print("[SMC_V7] Limit fiyati piyasada gecilmis -> Market emir gonderiliyor (", setup.tag, ").");
        }
     }

   double slDist  = setup.isBuy ? (entryPx - slPx) : (slPx - entryPx);
   if(slDist <= 0.0 || slDist < stopLvl) return false;

   double tpPx = (setup.tpPrice > 0.0) ? NormalizeDouble(setup.tpPrice, _Digits) : 0.0;
   if(IsXauM15V7Profile() && !useLimit)
     {
      double rr = (g_activeProfile == PROFILE_XAU_M15_SWEEP) ? InpSweepRR : InpH1ObRR;
      if(rr > 0.0)
         tpPx = NormalizeDouble(setup.isBuy ? (entryPx + rr * slDist) : (entryPx - rr * slDist), _Digits);
     }
   if(tpPx > 0.0 && MathAbs(tpPx - entryPx) < stopLvl)
      return false;

   double lot = CalculateLotSize(slDist);
   if(lot <= 0.0)
     {
      if(IsXauM15V7Profile())
        {
         if(InpSkipBelowMinLot)
           {
            Print("[SMC_V7] Hesaplanan lot < SYMBOL_VOLUME_MIN (", DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), 2), "), islem atlandi.");
            return false;
           }
         lot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
        }
      else
         return false;
     }

   ENUM_ORDER_TYPE mType = setup.isBuy ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(!HasEnoughMargin(mType, lot, entryPx)) return false;

   string comment = InpUseBlankComment ? "" : ("SMCV7_" + setup.tag + (setup.isBuy ? "_B" : "_S"));
   bool sent = false;

   if(useLimit)
     {
      sent = setup.isBuy
             ? trade.BuyLimit(lot, entryPx, _Symbol, slPx, tpPx, ORDER_TIME_SPECIFIED, setup.expiryTime, comment)
             : trade.SellLimit(lot, entryPx, _Symbol, slPx, tpPx, ORDER_TIME_SPECIFIED, setup.expiryTime, comment);
     }
   else
     {
      sent = setup.isBuy
             ? trade.Buy(lot, _Symbol, entryPx, slPx, tpPx, comment)
             : trade.Sell(lot, _Symbol, entryPx, slPx, tpPx, comment);
     }

   if(!sent)
     {
      DebugLog("Emir gonderilemedi: " + IntegerToString(trade.ResultRetcode()));
      return false;
     }

   if(!useLimit)
     {
      for(int i = PositionsTotal() - 1; i >= 0; i--)
        {
         ulong tk = PositionGetTicket(i);
         if(PositionSelectByTicket(tk) &&
            PositionGetString(POSITION_SYMBOL) == _Symbol &&
            (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagicNumber)
            EnsurePosState(PositionGetInteger(POSITION_IDENTIFIER), entryPx, slPx, tpPx);
        }
     }

   ObjectsDeleteAll(0, PREV_PREFIX);
   return true;
  }

bool DispatchSetup(const bool isBuy, const bool isLimit, const double limitPx,
                   const double slPx, const double tpPx, const datetime expiryT, const string tag)
  {
   PendingSetup s;
   s.active     = true;
   s.isBuy      = isBuy;
   s.isLimit    = isLimit;
   s.entryPrice = limitPx;
   s.slPrice    = slPx;
   s.tpPrice    = tpPx;
   s.expiryTime = expiryT;
   s.signalTime = TimeCurrent();
   s.tag        = tag;

   if(IsXauM15V7Profile())
     {
      datetime logBarT = (g_v7LastBarTime > 0) ? g_v7LastBarTime : iTime(_Symbol, PERIOD_M15, 1);
      LogV7SignalCSV(logBarT, isBuy, limitPx, slPx, tpPx, tag);
     }

   if(g_opMode == MODE_ALERT_MANUAL)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      if(!isLimit) s.entryPrice = isBuy ? ask : bid;
      g_alertSetup = s;
      DrawPreviewLines(g_alertSetup);
      string msg = StringFormat("SMC V7 KURULUM HAZIR | %s %s (%s) | Giris=%.5f SL=%.5f",
                                _Symbol, (isBuy ? "ALIS" : "SATIS"), tag, s.entryPrice, s.slPrice);
      Alert(msg);
      if(InpSendPushAlerts) SendNotification(msg);
      return true;
     }

   return ExecuteSetupOrder(s);
  }

//+------------------------------------------------------------------+
//| Bekleyen Limit Emir ve Acik Pozisyon Yonetimi                    |
//+------------------------------------------------------------------+
void ManagePendingOrders(const MqlDateTime &dt)
  {
   bool eodHit  = IsEODReached(dt);
   bool propLock = !IsPropEntryAllowed();
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);

   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong tk = OrderGetTicket(i);
      if(!OrderSelect(tk)) continue;
      if(OrderGetString(ORDER_SYMBOL) != _Symbol ||
         (ulong)OrderGetInteger(ORDER_MAGIC) != InpMagicNumber)
         continue;

      ENUM_ORDER_TYPE oType = (ENUM_ORDER_TYPE)OrderGetInteger(ORDER_TYPE);
      double op   = OrderGetDouble(ORDER_PRICE_OPEN);
      double sl   = OrderGetDouble(ORDER_SL);
      datetime exp = (datetime)OrderGetInteger(ORDER_TIME_EXPIRATION);

      bool slInvalid = (oType == ORDER_TYPE_BUY_LIMIT && sl > 0.0 && bid <= sl) ||
                       (oType == ORDER_TYPE_SELL_LIMIT && sl > 0.0 && ask >= sl);
      bool tp2Hit = false;
      if(IsXauM15V7Profile() && op > 0.0 && sl > 0.0)
        {
         double rd = MathAbs(op - sl);
         if(rd > 0.0)
           {
            if(oType == ORDER_TYPE_BUY_LIMIT  && bid >= op + 2.0 * rd) tp2Hit = true;
            if(oType == ORDER_TYPE_SELL_LIMIT && ask <= op - 2.0 * rd) tp2Hit = true;
           }
        }
      bool expired = (exp > 0 && TimeCurrent() >= exp);

      if(eodHit || propLock || slInvalid || tp2Hit || expired)
         trade.OrderDelete(tk);
     }
  }

void ManageOpenPositions(const MqlDateTime &dt)
  {
   bool eodHit    = IsEODReached(dt);
   ENUM_EXIT_STYLE exStyle = ResolveExitStyle();
   double stopLvl = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
   double frzLvl  = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_FREEZE_LEVEL) * _Point;
   double minLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double atr1    = GetBufVal(g_sigAtrHandle, 0, 1);

   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(!PositionSelectByTicket(tk)) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol ||
         (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagicNumber)
         continue;

      if(eodHit)
        {
         trade.PositionClose(tk);
         continue;
        }

      if(IsXauM15V7Profile())
        {
         int maxHoldMin = (g_activeProfile == PROFILE_XAU_M15_SWEEP) ? InpSweepMaxHoldMin : InpH1ObMaxHoldMin;
         if(maxHoldMin > 0)
           {
            datetime openTime = (datetime)PositionGetInteger(POSITION_TIME);
            if((TimeCurrent() - openTime) >= (long)maxHoldMin * 60)
              {
               trade.PositionClose(tk);
               continue;
              }
           }
        }

      long   posId  = PositionGetInteger(POSITION_IDENTIFIER);
      long   pType  = PositionGetInteger(POSITION_TYPE);
      bool   isBuy  = (pType == POSITION_TYPE_BUY);
      double op     = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl     = PositionGetDouble(POSITION_SL);
      double tp     = PositionGetDouble(POSITION_TP);
      double vol    = PositionGetDouble(POSITION_VOLUME);

      int stIdx = EnsurePosState(posId, op, sl, tp);
      if(stIdx < 0) continue;

      double initRisk = g_posStates[stIdx].initialRisk;
      if(initRisk <= 0.0) continue;

      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double curPx = isBuy ? bid : ask;

      if(isBuy && curPx > g_posStates[stIdx].maxFavPrice) g_posStates[stIdx].maxFavPrice = curPx;
      if(!isBuy && (g_posStates[stIdx].maxFavPrice <= op || curPx < g_posStates[stIdx].maxFavPrice))
         g_posStates[stIdx].maxFavPrice = curPx;

      double favDist = isBuy ? (g_posStates[stIdx].maxFavPrice - op) : (op - g_posStates[stIdx].maxFavPrice);
      double favR    = favDist / initRisk;

      // 1) Kismi TP (Partial + Trail modunda)
      if(exStyle == EXIT_PARTIAL_TRAIL && !g_posStates[stIdx].partialDone && InpPartialClosePct > 0.0)
        {
         double curFavR = (isBuy ? (curPx - op) : (op - curPx)) / initRisk;
         if(curFavR >= InpPartialTPR)
           {
            double closeVol = NormalizeLots(vol * (InpPartialClosePct / 100.0));
            if(closeVol >= minLot && (vol - closeVol) >= minLot)
              {
               if(trade.PositionClosePartial(tk, closeVol))
                 {
                  g_posStates[stIdx].partialDone = true;
                  if(!PositionSelectByTicket(tk)) continue;
                  sl  = PositionGetDouble(POSITION_SL);
                  tp  = PositionGetDouble(POSITION_TP);
                 }
              }
            else
              {
               g_posStates[stIdx].partialDone = true;
              }
           }
        }

      bool useBE    = (exStyle != EXIT_FIXED_RR) || InpUseBEOnFixedRR;
      bool useTrail = (exStyle == EXIT_TRAIL_ATR || exStyle == EXIT_PARTIAL_TRAIL);
      double newSL  = sl;

      // 2) Basabas (BE)
      if(useBE && !g_posStates[stIdx].beDone && InpBETriggerR > 0.0 && favR >= InpBETriggerR)
        {
         double bePx = isBuy ? NormalizeDouble(op + InpBEBufferPoints * _Point, _Digits)
                             : NormalizeDouble(op - InpBEBufferPoints * _Point, _Digits);
         if(isBuy && bePx > newSL && bePx <= (bid - stopLvl))
           {
            newSL = bePx;
            g_posStates[stIdx].beDone = true;
           }
         else if(!isBuy && (newSL <= 0.0 || bePx < newSL) && bePx >= (ask + stopLvl))
           {
            newSL = bePx;
            g_posStates[stIdx].beDone = true;
           }
        }

      // 3) Dinamik ATR Trailing Stop
      if(useTrail && atr1 > 0.0 && favR >= InpTrailStartR)
        {
         double trPx = isBuy ? NormalizeDouble(g_posStates[stIdx].maxFavPrice - InpTrailATRMult * atr1, _Digits)
                             : NormalizeDouble(g_posStates[stIdx].maxFavPrice + InpTrailATRMult * atr1, _Digits);
         if(isBuy && trPx > newSL && trPx <= (bid - stopLvl))
            newSL = trPx;
         else if(!isBuy && (newSL <= 0.0 || trPx < newSL) && trPx >= (ask + stopLvl))
            newSL = trPx;
        }

      if(MathAbs(newSL - sl) >= _Point)
        {
         if(frzLvl > 0.0 && MathAbs(curPx - sl) <= frzLvl) continue;
         trade.PositionModify(tk, newSL, tp);
        }
     }
  }

//+------------------------------------------------------------------+
//| HTF & Manuel Bias Yon Izni                                       |
//+------------------------------------------------------------------+
void ComputeHTFContext(bool &h4Bull, bool &h4Bear, bool &d1Bull, bool &d1Bear,
                       bool &adxAllowBuy, bool &adxAllowSell)
  {
   double h4C1   = iClose(_Symbol, PERIOD_H4, 1);
   double h4E50  = GetBufVal(g_h4Ema50Handle, 0, 1);
   double h4E50p = GetBufVal(g_h4Ema50Handle, 0, 4);
   double h4E200 = GetBufVal(g_h4Ema200Handle, 0, 1);
   double h4Adx  = GetBufVal(g_h4AdxHandle, 0, 1);
   double d1C1   = iClose(_Symbol, PERIOD_D1, 1);
   double d1E50  = GetBufVal(g_d1Ema50Handle, 0, 1);

   h4Bull = (h4C1 > 0.0 && h4E50 > 0.0 && h4E200 > 0.0 && h4C1 > h4E50 && h4E50 > h4E200 && h4E50 > h4E50p);
   h4Bear = (h4C1 > 0.0 && h4E50 > 0.0 && h4E200 > 0.0 && h4C1 < h4E50 && h4E50 < h4E200 && h4E50 < h4E50p);
   d1Bull = (d1C1 > 0.0 && d1E50 > 0.0 && d1C1 > d1E50);
   d1Bear = (d1C1 > 0.0 && d1E50 > 0.0 && d1C1 < d1E50);

   if(h4Adx > 0.0 && h4Adx < InpFxAdxThreshold)
     {
      adxAllowBuy  = true;
      adxAllowSell = true;
     }
   else
     {
      adxAllowBuy  = (h4C1 > h4E200);
      adxAllowSell = (h4C1 < h4E200);
     }

   string h4Tag = h4Bull ? "BULL" : (h4Bear ? "BEAR" : "YATAY");
   string d1Tag = d1Bull ? "BULL" : (d1Bear ? "BEAR" : "--");
   g_htfStatusText = StringFormat("D1:%s | H4:%s | ADX:%.1f", d1Tag, h4Tag, h4Adx);
  }

void ResolveDirectionPermissions(const bool autoBull, const bool autoBear,
                                 bool &allowBuy, bool &allowSell)
  {
   if(g_opMode == MODE_AUTO_FULL)
     {
      allowBuy  = autoBull;
      allowSell = autoBear;
      return;
     }

   // SEMI_AUTO_BIAS veya ALERT_MANUAL
   if(g_manualBias == BIAS_PAUSE)
     {
      allowBuy  = false;
      allowSell = false;
     }
   else if(g_manualBias == BIAS_LONG)
     {
      allowBuy  = InpManualOverridesHTF ? true : autoBull;
      allowSell = false;
     }
   else if(g_manualBias == BIAS_SHORT)
     {
      allowBuy  = false;
      allowSell = InpManualOverridesHTF ? true : autoBear;
     }
   else
     {
      allowBuy  = autoBull;
      allowSell = autoBear;
     }
  }

//+------------------------------------------------------------------+
//| PROFIL 1: XAUUSD M5 Sniper (H4 Bias -> H1/Seans Sweep -> CHoCH+FVG)
//+------------------------------------------------------------------+
void EvaluateXauSniper(const datetime bar1Time, const MqlDateTime &bar1Dt, const datetime dayStart,
                       const double atr1, const bool h4Bull, const bool h4Bear)
  {
   bool inLdn = (bar1Dt.hour == 8 && bar1Dt.min >= 30) || (bar1Dt.hour >= 9 && bar1Dt.hour < 12);
   bool inNy  = (bar1Dt.hour == 14 && bar1Dt.min >= 30) || (bar1Dt.hour >= 15 && bar1Dt.hour < 18);
   if(!inLdn && !inNy) return;

   string sessTag = inLdn ? "LDN" : "NY";
   if(inLdn && g_ldnTradesToday >= 1) return;
   if(inNy  && g_nyTradesToday  >= 1) return;

   bool allowBuy = false, allowSell = false;
   ResolveDirectionPermissions(h4Bull, h4Bear, allowBuy, allowSell);
   if(!allowBuy && !allowSell) return;

   // POI Havuzlari (Sifir Gelecek Sizintisi)
   int h1HiIdx = iHighest(_Symbol, PERIOD_H1, MODE_HIGH, 12, 1);
   int h1LoIdx = iLowest(_Symbol, PERIOD_H1, MODE_LOW, 12, 1);
   if(h1HiIdx < 1 || h1LoIdx < 1) return;
   double h1Hi = iHigh(_Symbol, PERIOD_H1, h1HiIdx);
   double h1Lo = iLow(_Symbol, PERIOD_H1, h1LoIdx);
   double pdh  = iHigh(_Symbol, PERIOD_D1, 1);
   double pdl  = iLow(_Symbol, PERIOD_D1, 1);

   double asiaHi = 0.0, asiaLo = 0.0, ldnHi = 0.0, ldnLo = 0.0;
   bool asiaOk = (bar1Dt.hour >= 8)  && GetRangeBetween(PERIOD_M5, dayStart, dayStart + 8 * 3600, asiaHi, asiaLo);
   bool ldnOk  = (bar1Dt.hour >= 14) && GetRangeBetween(PERIOD_M5, dayStart + 8 * 3600, dayStart + 14 * 3600, ldnHi, ldnLo);

   double high1  = iHigh(_Symbol, PERIOD_M5, 1);
   double low1   = iLow(_Symbol, PERIOD_M5, 1);
   double close1 = iClose(_Symbol, PERIOD_M5, 1);
   double open2  = iOpen(_Symbol, PERIOD_M5, 2);
   double close2 = iClose(_Symbol, PERIOD_M5, 2);
   double high3  = iHigh(_Symbol, PERIOD_M5, 3);
   double low3   = iLow(_Symbol, PERIOD_M5, 3);

   bool sweptLo = (low1 < h1Lo) || (pdl > 0.0 && low1 < pdl) || (asiaOk && low1 < asiaLo) || (ldnOk && low1 < ldnLo);
   bool sweptHi = (high1 > h1Hi) || (pdh > 0.0 && high1 > pdh) || (asiaOk && high1 > asiaHi) || (ldnOk && high1 > ldnHi);

   long armSec = (long)MathMax(3, InpXauArmBars) * (long)g_signalBarSec;
   if(allowBuy && sweptLo)
     {
      g_armedBullAnchor    = (bar1Time > g_armedBullUntilTime) ? low1 : MathMin(g_armedBullAnchor, low1);
      g_armedBullUntilTime = bar1Time + (datetime)armSec;
     }
   if(allowSell && sweptHi)
     {
      g_armedBearAnchor    = (bar1Time > g_armedBearUntilTime) ? high1 : MathMax(g_armedBearAnchor, high1);
      g_armedBearUntilTime = bar1Time + (datetime)armSec;
     }

   int swHiIdx = iHighest(_Symbol, PERIOD_M5, MODE_HIGH, 6, 2);
   int swLoIdx = iLowest(_Symbol, PERIOD_M5, MODE_LOW, 6, 2);
   if(swHiIdx < 2 || swLoIdx < 2) return;
   double swHi6 = iHigh(_Symbol, PERIOD_M5, swHiIdx);
   double swLo6 = iLow(_Symbol, PERIOD_M5, swLoIdx);

   int aLoIdx = iLowest(_Symbol, PERIOD_M5, MODE_LOW, 6, 1);
   int aHiIdx = iHighest(_Symbol, PERIOD_M5, MODE_HIGH, 6, 1);
   double anchorLo6 = (aLoIdx >= 1) ? iLow(_Symbol, PERIOD_M5, aLoIdx) : low1;
   double anchorHi6 = (aHiIdx >= 1) ? iHigh(_Symbol, PERIOD_M5, aHiIdx) : high1;

   double minSL = MathMax(1.20 * atr1, InpXauMinSLDollars);
   double maxSL = MathMax(4.00 * atr1, minSL * 1.30);
   double buf   = 0.20 * atr1;
   ENUM_EXIT_STYLE exStyle = ResolveExitStyle();
   datetime expiryT = TimeCurrent() + (datetime)(MathMax(2, InpXauLimitExpiry) * g_signalBarSec);

   // Bullish CHoCH + Bull FVG Limit Retest
   bool bullFvg = (high3 < low1) && ((low1 - high3) >= 0.20 * atr1) && (close2 > open2);
   if(allowBuy && bar1Time <= g_armedBullUntilTime && close1 > swHi6 && bullFvg)
     {
      double limPx  = low1;
      double anch   = MathMin(g_armedBullAnchor, anchorLo6);
      double slDist = MathMax(limPx - (anch - buf), minSL);
      if(slDist <= maxSL)
        {
         double slPx = limPx - slDist;
         double tpPx = (exStyle == EXIT_FIXED_RR) ? (limPx + slDist * InpRiskReward) : 0.0;
         if(DispatchSetup(true, true, limPx, slPx, tpPx, expiryT, "XAU_" + sessTag))
           {
            g_armedBullUntilTime = 0;
            if(inLdn) g_ldnTradesToday++; else g_nyTradesToday++;
           }
        }
      return;
     }

   // Bearish CHoCH + Bear FVG Limit Retest
   bool bearFvg = (low3 > high1) && ((low3 - high1) >= 0.20 * atr1) && (close2 < open2);
   if(allowSell && bar1Time <= g_armedBearUntilTime && close1 < swLo6 && bearFvg)
     {
      double limPx  = high1;
      double anch   = MathMax(g_armedBearAnchor, anchorHi6);
      double slDist = MathMax((anch + buf) - limPx, minSL);
      if(slDist <= maxSL)
        {
         double slPx = limPx + slDist;
         double tpPx = (exStyle == EXIT_FIXED_RR) ? (limPx - slDist * InpRiskReward) : 0.0;
         if(DispatchSetup(false, true, limPx, slPx, tpPx, expiryT, "XAU_" + sessTag))
           {
            g_armedBearUntilTime = 0;
            if(inLdn) g_ldnTradesToday++; else g_nyTradesToday++;
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| PROFIL 2: Nasdaq (USTEC M15) — D1 Bias + NY ORB Kirilim          |
//+------------------------------------------------------------------+
void EvaluateNqOrb(const datetime bar1Time, const MqlDateTime &bar1Dt, const datetime dayStart,
                   const double atr1, const bool d1Bull, const bool d1Bear)
  {
   if(g_dayTradesToday >= 1) return;

   int nowM = bar1Dt.hour * 60 + bar1Dt.min;
   int orbM = InpNqOrbHour * 60 + InpNqOrbMin;
   int endM = InpNqEndHour * 60 + InpNqEndMin;
   if(nowM <= orbM || nowM > endM) return;

   datetime orbTime = dayStart + (datetime)(orbM * 60);
   int orbShift = iBarShift(_Symbol, PERIOD_M15, orbTime, true);
   if(orbShift < 2) return;
   double orbHi = iHigh(_Symbol, PERIOD_M15, orbShift);
   double orbLo = iLow(_Symbol, PERIOD_M15, orbShift);
   if(orbHi <= orbLo) return;

   bool allowBuy = false, allowSell = false;
   ResolveDirectionPermissions(d1Bull, d1Bear, allowBuy, allowSell);
   if(!allowBuy && !allowSell) return;

   double open1  = iOpen(_Symbol, PERIOD_M15, 1);
   double high1  = iHigh(_Symbol, PERIOD_M15, 1);
   double low1   = iLow(_Symbol, PERIOD_M15, 1);
   double close1 = iClose(_Symbol, PERIOD_M15, 1);
   double body1  = MathAbs(close1 - open1);
   double rng1   = high1 - low1;
   if(rng1 <= 0.0 || body1 < 0.35 * atr1) return;

   double minSL = MathMax(atr1, InpNqMinSLPoints);
   double maxSL = MathMax(3.0 * atr1, minSL * 1.25);
   ENUM_EXIT_STYLE exStyle = ResolveExitStyle();

   if(allowBuy && close1 > orbHi && open1 <= orbHi && ((close1 - low1) / rng1) >= 0.55)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double slDist = MathMax(minSL, MathMin(maxSL, ask - orbLo));
      double slPx = ask - slDist;
      double tpPx = (exStyle == EXIT_FIXED_RR) ? (ask + slDist * InpRiskReward) : 0.0;
      if(DispatchSetup(true, false, ask, slPx, tpPx, 0, "NQ_ORB"))
         g_dayTradesToday++;
     }
   else if(allowSell && close1 < orbLo && open1 >= orbLo && ((high1 - close1) / rng1) >= 0.55)
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double slDist = MathMax(minSL, MathMin(maxSL, orbHi - bid));
      double slPx = bid + slDist;
      double tpPx = (exStyle == EXIT_FIXED_RR) ? (bid - slDist * InpRiskReward) : 0.0;
      if(DispatchSetup(false, false, bid, slPx, tpPx, 0, "NQ_ORB"))
         g_dayTradesToday++;
     }
  }

//+------------------------------------------------------------------+
//| PROFIL 3: Major FX (M15) — H4 ADX/EMA Rejim Kapili Killzone Sweep|
//+------------------------------------------------------------------+
void EvaluateFxSweep(const datetime bar1Time, const MqlDateTime &bar1Dt, const datetime dayStart,
                     const double atr1, const bool adxAllowBuy, const bool adxAllowSell)
  {
   bool inLdn = IsHourInWindow(bar1Dt.hour, 9, 12);
   bool inNy  = IsHourInWindow(bar1Dt.hour, 15, 17);
   if(!inLdn && !inNy) return;

   if(inLdn && g_ldnTradesToday >= 1) return;
   if(inNy  && g_nyTradesToday  >= 1) return;

   double refHi = 0.0, refLo = 0.0;
   bool refOk = inLdn ? GetRangeBetween(PERIOD_M15, dayStart, dayStart + 8 * 3600, refHi, refLo)
                      : GetRangeBetween(PERIOD_M15, dayStart + 9 * 3600, dayStart + 14 * 3600, refHi, refLo);
   if(!refOk) return;

   bool allowBuy = false, allowSell = false;
   ResolveDirectionPermissions(adxAllowBuy, adxAllowSell, allowBuy, allowSell);
   if(!allowBuy && !allowSell) return;

   double open1  = iOpen(_Symbol, PERIOD_M15, 1);
   double high1  = iHigh(_Symbol, PERIOD_M15, 1);
   double low1   = iLow(_Symbol, PERIOD_M15, 1);
   double close1 = iClose(_Symbol, PERIOD_M15, 1);
   double body1  = MathAbs(close1 - open1);
   double rng1   = high1 - low1;
   if(rng1 <= 0.0 || body1 < 0.35 * atr1) return;

   string uSym = _Symbol;
   StringToUpper(uSym);
   double minPips = (StringFind(uSym, "EURUSD") >= 0) ? InpFxMinSLPipsEUR : InpFxMinSLPipsOther;
   double minSL   = MathMax(0.60 * atr1, minPips * GetPipSize());
   double maxSL   = MathMax(3.00 * atr1, minSL * 1.15);
   double buf     = 0.15 * atr1;
   ENUM_EXIT_STYLE exStyle = ResolveExitStyle();
   string sTag = inLdn ? "FX_LDN" : "FX_NY";

   if(allowBuy && low1 < refLo && close1 > refLo && close1 > open1 && ((close1 - low1) / rng1) >= 0.60)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double slDist = MathMax(minSL, ask - (low1 - buf));
      if(slDist <= maxSL)
        {
         double slPx = ask - slDist;
         double tpPx = (exStyle == EXIT_FIXED_RR) ? (ask + slDist * InpRiskReward) : 0.0;
         if(DispatchSetup(true, false, ask, slPx, tpPx, 0, sTag))
           {
            if(inLdn) g_ldnTradesToday++; else g_nyTradesToday++;
           }
        }
     }
   else if(allowSell && high1 > refHi && close1 < refHi && close1 < open1 && ((high1 - close1) / rng1) >= 0.60)
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double slDist = MathMax(minSL, (high1 + buf) - bid);
      if(slDist <= maxSL)
        {
         double slPx = bid + slDist;
         double tpPx = (exStyle == EXIT_FIXED_RR) ? (bid - slDist * InpRiskReward) : 0.0;
         if(DispatchSetup(false, false, bid, slPx, tpPx, 0, sTag))
           {
            if(inLdn) g_ldnTradesToday++; else g_nyTradesToday++;
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| XAU M15 V7 Ortak Yardimcilar & Profiller (Sweep T2 & 1H-OB M1)   |
//+------------------------------------------------------------------+
struct H1ObZoneV7
  {
   datetime availTime;
   int      dir;
   double   top;
   double   bot;
  };

void ComputeWilderAtrArray(const MqlRates &rates[], const int count, const int period, double &atrOut[])
  {
   ArrayResize(atrOut, count);
   if(count <= 0) return;
   atrOut[0] = rates[0].high - rates[0].low;
   for(int i = 1; i < count; i++)
     {
      double tr1 = rates[i].high - rates[i].low;
      double tr2 = MathAbs(rates[i].high - rates[i - 1].close);
      double tr3 = MathAbs(rates[i].low  - rates[i - 1].close);
      double tr  = MathMax(tr1, MathMax(tr2, tr3));
      atrOut[i]  = atrOut[i - 1] + (tr - atrOut[i - 1]) / (double)period;
     }
  }

int GetClosedHtfBias(const ENUM_TIMEFRAMES tf, const datetime barTime,
                     const int ema20Handle, const int ema50Handle)
  {
   int sh = iBarShift(_Symbol, tf, barTime, false) + 1;
   if(sh < 1) return 0;
   double c1  = iClose(_Symbol, tf, sh);
   double e20 = GetBufVal(ema20Handle, 0, sh);
   double e50 = GetBufVal(ema50Handle, 0, sh);
   if(c1 <= 0.0 || e20 <= 0.0 || e50 <= 0.0) return 0;
   if(e20 > e50 && c1 > e50) return 1;
   if(e20 < e50 && c1 < e50) return -1;
   return 0;
  }

bool DirAllowedV7(const int dir, const int h4b, const int h1b, const bool requireH1)
  {
   bool autoBull = (h4b == 1) && (!requireH1 || h1b == 1);
   bool autoBear = (h4b == -1) && (!requireH1 || h1b == -1);
   bool allowBuy = false, allowSell = false;
   ResolveDirectionPermissions(autoBull, autoBear, allowBuy, allowSell);
   return (dir == 1) ? allowBuy : allowSell;
  }

void PushH1ObZoneCapped(H1ObZoneV7 &arr[], const H1ObZoneV7 &z)
  {
   int sz = ArraySize(arr);
   if(sz >= 10)
     {
      for(int k = 1; k < sz; k++)
         arr[k - 1] = arr[k];
      arr[sz - 1] = z;
     }
   else
     {
      ArrayResize(arr, sz + 1);
      arr[sz] = z;
     }
  }

void EvaluateXauM15Sweep(const datetime bar1Time)
  {
   const int N = 400;
   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   int cnt = CopyRates(_Symbol, PERIOD_M15, 1, N, rates);
   if(cnt < 40) return;

   double atr[];
   ComputeWilderAtrArray(rates, cnt, 14, atr);

   datetime curDay = 0, cachedD1Day = 0;
   double   pdh = 0.0, pdl = 0.0;
   double   dayHi = 0.0, dayLo = 0.0;
   double   accAh = 0.0, accAl = 0.0, asiaH = 0.0, asiaL = 0.0;
   double   accLh = 0.0, accLl = 0.0, ldnH  = 0.0, ldnL  = 0.0;
   bool     hasAccA = false, hasAsia = false, hasAccL = false, hasLdn = false;

   int      bullSwp = -999, bullMss = -999, bullFvg = -999;
   int      bearSwp = -999, bearMss = -999, bearFvg = -999;
   double   bullSwpLo = 0.0, bearSwpHi = 0.0, bullFvgTop = 0.0, bearFvgBot = 0.0;
   bool     hasBullFvgTop = false, hasBearFvgBot = false;
   int      lastQualBullSwp = -999, lastQualBearSwp = -999;

   for(int i = 0; i < cnt; i++)
     {
      MqlDateTime dt;
      TimeToStruct(rates[i].time, dt);
      int hm = dt.hour * 60 + dt.min;
      MqlDateTime d0 = dt;
      d0.hour = 0; d0.min = 0; d0.sec = 0;
      datetime dDay = StructToTime(d0);

      if(dDay != curDay)
        {
         curDay = dDay;
         dayHi  = rates[i].high;
         dayLo  = rates[i].low;
         accAh = 0.0; accAl = 0.0; hasAccA = false;
         asiaH = 0.0; asiaL = 0.0; hasAsia = false;
         accLh = 0.0; accLl = 0.0; hasAccL = false;
         ldnH  = 0.0; ldnL  = 0.0; hasLdn  = false;
        }
      else
        {
         dayHi = MathMax(dayHi, rates[i].high);
         dayLo = MathMin(dayLo, rates[i].low);
        }

      if(hm >= 420 && hasAccA) { asiaH = accAh; asiaL = accAl; hasAsia = true; }
      if(hm >= 720 && hasAccL) { ldnH  = accLh; ldnL  = accLl; hasLdn  = true; }

      if(hm >= 0 && hm < 420)
        {
         if(!hasAccA) { accAh = rates[i].high; accAl = rates[i].low; hasAccA = true; }
         else         { accAh = MathMax(accAh, rates[i].high); accAl = MathMin(accAl, rates[i].low); }
        }
      else if(hm >= 420 && hm < 720)
        {
         if(!hasAccL) { accLh = rates[i].high; accLl = rates[i].low; hasAccL = true; }
         else         { accLh = MathMax(accLh, rates[i].high); accLl = MathMin(accLl, rates[i].low); }
        }

      if(i < 20) continue;
      if(dt.day_of_week == SATURDAY || dt.day_of_week == SUNDAY) continue;
      double a = atr[i];
      if(a <= 0.0) continue;

      if(dDay != cachedD1Day)
        {
         cachedD1Day = dDay;
         int dSh = iBarShift(_Symbol, PERIOD_D1, rates[i].time, false) + 1;
         pdh = (dSh >= 1) ? iHigh(_Symbol, PERIOD_D1, dSh) : 0.0;
         pdl = (dSh >= 1) ? iLow(_Symbol,  PERIOD_D1, dSh) : 0.0;
        }

      double o = rates[i].open, h = rates[i].high, l = rates[i].low, c = rates[i].close;

      bool swpB = (c > o && (c - o) >= 0.25 * a &&
                  ((hasAsia && l < asiaL && c > asiaL) ||
                   (hasLdn  && l < ldnL  && c > ldnL)  ||
                   (pdl > 0.0 && l < pdl && c > pdl)));
      if(swpB)
        {
         bullSwp = i; bullSwpLo = l;
         bullMss = -999; bullFvg = -999;
         bullFvgTop = 0.0; hasBullFvgTop = false;
        }

      bool swpS = (c < o && (o - c) >= 0.25 * a &&
                  ((hasAsia && h > asiaH && c < asiaH) ||
                   (hasLdn  && h > ldnH  && c < ldnH)  ||
                   (pdh > 0.0 && h > pdh && c < pdh)));
      if(swpS)
        {
         bearSwp = i; bearSwpHi = h;
         bearMss = -999; bearFvg = -999;
         bearFvgBot = 0.0; hasBearFvgBot = false;
        }

      if((i - bullSwp) <= 12 && bullMss < bullSwp && c > o && (c - o) >= 0.35 * a)
        {
         double max6 = rates[i - 6].high;
         for(int q = i - 5; q <= i - 1; q++) max6 = MathMax(max6, rates[q].high);
         if(c > max6) bullMss = i;
        }

      if((i - bearSwp) <= 12 && bearMss < bearSwp && c < o && (o - c) >= 0.35 * a)
        {
         double min6 = rates[i - 6].low;
         for(int q = i - 5; q <= i - 1; q++) min6 = MathMin(min6, rates[q].low);
         if(c < min6) bearMss = i;
        }

      if((i - bullSwp) <= 12 && c > o && (l - rates[i - 2].high) >= 0.30 * a)
        {
         bullFvg = i; bullFvgTop = l; hasBullFvgTop = true;
        }
      if((i - bearSwp) <= 12 && c < o && (rates[i - 2].low - h) >= 0.30 * a)
        {
         bearFvg = i; bearFvgBot = h; hasBearFvgBot = true;
        }

      bool inSess = ((hm >= 930 && hm < 1200) || (hm >= 420 && hm < 690));

      // Bullish evaluated before bearish
      if((i - bullSwp) <= 12 && bullMss >= bullSwp && bullSwp != lastQualBullSwp)
        {
         bool hasFvg = (bullFvg >= bullSwp && hasBullFvgTop);
         if(inSess && hasFvg)
           {
            double e = MathMin(bullFvgTop, c);
            double min12 = l;
            for(int q = MathMax(0, i - 11); q < i; q++) min12 = MathMin(min12, rates[q].low);
            double anc   = MathMin(bullSwpLo, min12);
            double rawSl = anc - 0.15 * a;
            double riskD = MathMax(e - rawSl, MathMax(0.60 * a, e * 0.0025));
            double slPx  = e - riskD;
            bool   unt   = (pdl > 0.0 && dayLo > pdl && pdl < slPx);
            double mag   = unt ? ((slPx - pdl) / riskD) : 1e9;
            if(e > 0.0 && (riskD / e) <= 0.015 && mag > 1.5)
              {
               int h4b = GetClosedHtfBias(PERIOD_H4, rates[i].time, g_h4Ema20Handle, g_h4Ema50Handle);
               if(DirAllowedV7(1, h4b, 0, false))
                 {
                  lastQualBullSwp = bullSwp;
                  if(i == cnt - 1)
                    {
                     double tpPx = e + InpSweepRR * riskD;
                     datetime expT = bar1Time + (datetime)((1 + MathMax(1, InpSweepLimitBars)) * g_signalBarSec);
                     DispatchSetup(true, true, e, slPx, tpPx, expT, "XAU_M15_SWEEP");
                     return;
                    }
                 }
              }
           }
        }

      if((i - bearSwp) <= 12 && bearMss >= bearSwp && bearSwp != lastQualBearSwp)
        {
         bool hasFvg = (bearFvg >= bearSwp && hasBearFvgBot);
         if(inSess && hasFvg)
           {
            double e = MathMax(bearFvgBot, c);
            double max12 = h;
            for(int q = MathMax(0, i - 11); q < i; q++) max12 = MathMax(max12, rates[q].high);
            double anc   = MathMax(bearSwpHi, max12);
            double rawSl = anc + 0.15 * a;
            double riskD = MathMax(rawSl - e, MathMax(0.60 * a, e * 0.0025));
            double slPx  = e + riskD;
            bool   unt   = (pdh > 0.0 && dayHi < pdh && pdh > slPx);
            double mag   = unt ? ((pdh - slPx) / riskD) : 1e9;
            if(e > 0.0 && (riskD / e) <= 0.015 && mag > 1.5)
              {
               int h4b = GetClosedHtfBias(PERIOD_H4, rates[i].time, g_h4Ema20Handle, g_h4Ema50Handle);
               if(DirAllowedV7(-1, h4b, 0, false))
                 {
                  lastQualBearSwp = bearSwp;
                  if(i == cnt - 1)
                    {
                     double tpPx = e - InpSweepRR * riskD;
                     datetime expT = bar1Time + (datetime)((1 + MathMax(1, InpSweepLimitBars)) * g_signalBarSec);
                     DispatchSetup(false, true, e, slPx, tpPx, expT, "XAU_M15_SWEEP");
                     return;
                    }
                 }
              }
           }
        }
     }
  }

void EvaluateXauM15H1Ob(const datetime bar1Time)
  {
   const int H1_N  = 800;
   const int M15_N = 3000;
   MqlRates h1Rates[];
   ArraySetAsSeries(h1Rates, false);
   int h1Cnt = CopyRates(_Symbol, PERIOD_H1, 1, H1_N, h1Rates);
   if(h1Cnt < 25) return;

   double h1Atr[];
   ComputeWilderAtrArray(h1Rates, h1Cnt, 14, h1Atr);

   H1ObZoneV7 zones[];
   ArrayResize(zones, 0);
   for(int k = 16; k < h1Cnt; k++)
     {
      double ha = h1Atr[k];
      if(ha <= 0.0) continue;
      datetime avail = h1Rates[k].time + 3600;
      double prevHi = h1Rates[k - 5].high, prevLo = h1Rates[k - 5].low;
      for(int q = k - 4; q <= k - 1; q++)
        {
         prevHi = MathMax(prevHi, h1Rates[q].high);
         prevLo = MathMin(prevLo, h1Rates[q].low);
        }
      if(h1Rates[k].close > prevHi && (h1Rates[k].close - h1Rates[k].open) >= 0.50 * ha)
        {
         for(int j = k - 1; j >= MathMax(0, k - 3); j--)
           {
            if(h1Rates[j].close < h1Rates[j].open)
              {
               int zsz = ArraySize(zones);
               ArrayResize(zones, zsz + 1);
               zones[zsz].availTime = avail;
               zones[zsz].dir       = 1;
               zones[zsz].top       = h1Rates[j].high;
               zones[zsz].bot       = h1Rates[j].low;
               break;
              }
           }
        }
      if(h1Rates[k].close < prevLo && (h1Rates[k].open - h1Rates[k].close) >= 0.50 * ha)
        {
         for(int j = k - 1; j >= MathMax(0, k - 3); j--)
           {
            if(h1Rates[j].close > h1Rates[j].open)
              {
               int zsz = ArraySize(zones);
               ArrayResize(zones, zsz + 1);
               zones[zsz].availTime = avail;
               zones[zsz].dir       = -1;
               zones[zsz].top       = h1Rates[j].high;
               zones[zsz].bot       = h1Rates[j].low;
               break;
              }
           }
        }
     }

   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   int cnt = CopyRates(_Symbol, PERIOD_M15, 1, M15_N, rates);
   int L   = MathMax(2, InpH1ObSwingLen);
   int win = 2 * L + 1;
   if(cnt < MathMax(30, win + 4)) return;

   double atr[];
   ComputeWilderAtrArray(rates, cnt, 14, atr);

   H1ObZoneV7 bullObs[], bearObs[];
   ArrayResize(bullObs, 0);
   ArrayResize(bearObs, 0);
   int zIdx = 0, nz = ArraySize(zones);

   double lastSwgHi = 0.0, lastSwgLo = 0.0;
   bool   hasSwgHi = false, hasSwgLo = false;
   bool   hiBroken = true, loBroken = true;
   int    tapBullBar = -999, tapBearBar = -999;
   double tapBullExt = 0.0, tapBearExt = 0.0;
   bool   hasTapBullExt = false, hasTapBearExt = false;

   int startIdx = MathMax(20, win + 2);
   for(int i = startIdx; i < cnt; i++)
     {
      datetime ti = rates[i].time;
      while(zIdx < nz && zones[zIdx].availTime <= ti)
        {
         if(zones[zIdx].dir == 1) PushH1ObZoneCapped(bullObs, zones[zIdx]);
         else                     PushH1ObZoneCapped(bearObs, zones[zIdx]);
         zIdx++;
        }

      double hi = rates[i].high, li = rates[i].low, ci = rates[i].close;

      // Update active Bull OBs
      H1ObZoneV7 keptB[];
      ArrayResize(keptB, 0);
      double tbPx = 0.0; bool hasTb = false;
      for(int z = 0; z < ArraySize(bullObs); z++)
        {
         if(ci < bullObs[z].bot) continue;
         int ksz = ArraySize(keptB);
         ArrayResize(keptB, ksz + 1);
         keptB[ksz] = bullObs[z];
         if(li <= bullObs[z].top && hi >= bullObs[z].bot)
           {
            tbPx = (!hasTb) ? bullObs[z].bot : MathMin(tbPx, bullObs[z].bot);
            hasTb = true;
           }
        }
      ArrayResize(bullObs, ArraySize(keptB));
      for(int z = 0; z < ArraySize(keptB); z++) bullObs[z] = keptB[z];
      if(hasTb) { tapBullBar = i; tapBullExt = tbPx; hasTapBullExt = true; }

      // Update active Bear OBs
      H1ObZoneV7 keptS[];
      ArrayResize(keptS, 0);
      double ttPx = 0.0; bool hasTt = false;
      for(int z = 0; z < ArraySize(bearObs); z++)
        {
         if(ci > bearObs[z].top) continue;
         int ksz = ArraySize(keptS);
         ArrayResize(keptS, ksz + 1);
         keptS[ksz] = bearObs[z];
         if(li <= bearObs[z].top && hi >= bearObs[z].bot)
           {
            ttPx = (!hasTt) ? bearObs[z].top : MathMax(ttPx, bearObs[z].top);
            hasTt = true;
           }
        }
      ArrayResize(bearObs, ArraySize(keptS));
      for(int z = 0; z < ArraySize(keptS); z++) bearObs[z] = keptS[z];
      if(hasTt) { tapBearBar = i; tapBearExt = ttPx; hasTapBearExt = true; }

      // Causal pivot confirmed at p = i - L (strict < left, <= right for high; strict > left, >= right for low)
      int p = i - L;
      bool isPH = true, isPL = true;
      for(int q = p - L; q < p; q++)
        {
         if(rates[q].high >= rates[p].high) isPH = false;
         if(rates[q].low  <= rates[p].low)  isPL = false;
        }
      for(int q = p + 1; q <= p + L; q++)
        {
         if(rates[q].high > rates[p].high) isPH = false;
         if(rates[q].low  < rates[p].low)  isPL = false;
        }
      if(isPH) { lastSwgHi = rates[p].high; hasSwgHi = true; hiBroken = false; }
      if(isPL) { lastSwgLo = rates[p].low;  hasSwgLo = true; loBroken = false; }

      bool bullBrk = (!hiBroken && hasSwgHi && ci > lastSwgHi);
      bool bearBrk = (!loBroken && hasSwgLo && ci < lastSwgLo);
      if(bullBrk) hiBroken = true;
      if(bearBrk) loBroken = true;

      if(i < cnt - 1) continue;

      MqlDateTime dt;
      TimeToStruct(ti, dt);
      if(dt.day_of_week == SATURDAY || dt.day_of_week == SUNDAY) return;
      double a = atr[i];
      if(a <= 0.0) return;
      int hm = dt.hour * 60 + dt.min;
      bool inSess = ((hm >= 930 && hm < 1200) || (hm >= 420 && hm < 690));
      if(!inSess || (!bullBrk && !bearBrk)) return;

      int h4b = GetClosedHtfBias(PERIOD_H4, bar1Time, g_h4Ema20Handle, g_h4Ema50Handle);
      int h1b = GetClosedHtfBias(PERIOD_H1, bar1Time, g_h1Ema20Handle, g_h1Ema50Handle);

      if(bullBrk && tapBullBar >= 0 && (i - tapBullBar) <= 12 && DirAllowedV7(1, h4b, h1b, true))
        {
         int wStart = MathMax(0, i - (win + 1));
         double swLo = rates[i].low;
         for(int q = wStart; q < i; q++) swLo = MathMin(swLo, rates[q].low);
         double anc   = hasTapBullExt ? MathMin(swLo, tapBullExt) : swLo;
         double slPx  = anc - InpH1ObSlAtr * a;
         double riskD = ci - slPx;
         if(riskD >= 0.50 * a && ci > 0.0 && (riskD / ci) <= 0.015)
           {
            double tpPx = ci + InpH1ObRR * riskD;
            DispatchSetup(true, false, ci, slPx, tpPx, 0, "XAU_M15_H1OB");
            return;
           }
        }

      if(bearBrk && tapBearBar >= 0 && (i - tapBearBar) <= 12 && DirAllowedV7(-1, h4b, h1b, true))
        {
         int wStart = MathMax(0, i - (win + 1));
         double swHi = rates[i].high;
         for(int q = wStart; q < i; q++) swHi = MathMax(swHi, rates[q].high);
         double anc   = hasTapBearExt ? MathMax(swHi, tapBearExt) : swHi;
         double slPx  = anc + InpH1ObSlAtr * a;
         double riskD = slPx - ci;
         if(riskD >= 0.50 * a && ci > 0.0 && (riskD / ci) <= 0.015)
           {
            double tpPx = ci - InpH1ObRR * riskD;
            DispatchSetup(false, false, ci, slPx, tpPx, 0, "XAU_M15_H1OB");
            return;
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Interaktif Grafik Kontrol Paneli (Sol Ust — One-Click Altinda)   |
//+------------------------------------------------------------------+
void MakePanelRect(const string name, const int x, const int y, const int w, const int h, const color bg, const color brd)
  {
   ObjectCreate(0, name, OBJ_RECTANGLE_LABEL, 0, 0, 0);
   ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, name, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, name, OBJPROP_XSIZE, w);
   ObjectSetInteger(0, name, OBJPROP_YSIZE, h);
   ObjectSetInteger(0, name, OBJPROP_BGCOLOR, bg);
   ObjectSetInteger(0, name, OBJPROP_COLOR, brd);
   ObjectSetInteger(0, name, OBJPROP_BORDER_TYPE, BORDER_FLAT);
   ObjectSetInteger(0, name, OBJPROP_BACK, false);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
  }

void MakePanelLabel(const string name, const int x, const int y, const string txt, const color col, const int fSize = 8)
  {
   ObjectCreate(0, name, OBJ_LABEL, 0, 0, 0);
   ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, name, OBJPROP_YDISTANCE, y);
   ObjectSetString(0, name, OBJPROP_TEXT, txt);
   ObjectSetString(0, name, OBJPROP_FONT, "Consolas");
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, fSize);
   ObjectSetInteger(0, name, OBJPROP_COLOR, col);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
  }

void MakePanelButton(const string name, const int x, const int y, const int w, const int h, const string txt, const color bg, const color fg)
  {
   ObjectCreate(0, name, OBJ_BUTTON, 0, 0, 0);
   ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, name, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, name, OBJPROP_XSIZE, w);
   ObjectSetInteger(0, name, OBJPROP_YSIZE, h);
   ObjectSetString(0, name, OBJPROP_TEXT, txt);
   ObjectSetString(0, name, OBJPROP_FONT, "Consolas");
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, 8);
   ObjectSetInteger(0, name, OBJPROP_BGCOLOR, bg);
   ObjectSetInteger(0, name, OBJPROP_COLOR, fg);
   ObjectSetInteger(0, name, OBJPROP_BORDER_COLOR, clrDimGray);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
  }

void CreatePanel()
  {
   ObjectsDeleteAll(0, UI_PREFIX);
   int x0 = 10, y0 = 95, w = 290, h = 236;

   MakePanelRect(UI_PREFIX + "BG", x0, y0, w, h, C'18,22,29', C'55,65,81');
   MakePanelLabel(UI_PREFIX + "HDR", x0 + 8, y0 + 6, "SMC V7.00 HYBRID PROP PANEL", clrGold, 9);

   // Mod Butonlari
   MakePanelButton(UI_PREFIX + "M_AUTO",  x0 + 8,   y0 + 26, 86, 20, "AUTO",  C'35,42,54', clrWhite);
   MakePanelButton(UI_PREFIX + "M_SEMI",  x0 + 101, y0 + 26, 86, 20, "SEMI",  C'35,42,54', clrWhite);
   MakePanelButton(UI_PREFIX + "M_ALERT", x0 + 194, y0 + 26, 88, 20, "ALERT", C'35,42,54', clrWhite);

   // Yon Butonlari
   MakePanelButton(UI_PREFIX + "B_LONG",  x0 + 8,   y0 + 50, 64, 20, "LONG",  C'35,42,54', clrWhite);
   MakePanelButton(UI_PREFIX + "B_SHORT", x0 + 77,  y0 + 50, 64, 20, "SHORT", C'35,42,54', clrWhite);
   MakePanelButton(UI_PREFIX + "B_BOTH",  x0 + 146, y0 + 50, 64, 20, "BOTH",  C'35,42,54', clrWhite);
   MakePanelButton(UI_PREFIX + "B_PAUSE", x0 + 215, y0 + 50, 67, 20, "PAUSE", C'35,42,54', clrWhite);

   // Bilgi Satirlari
   MakePanelLabel(UI_PREFIX + "L_PROF", x0 + 8, y0 + 78,  "Profil: --", clrSilver);
   MakePanelLabel(UI_PREFIX + "L_STAT", x0 + 8, y0 + 96,  "Durum : --", clrLimeGreen);
   MakePanelLabel(UI_PREFIX + "L_HTF",  x0 + 8, y0 + 114, "HTF   : --", clrDeepSkyBlue);
   MakePanelLabel(UI_PREFIX + "L_DD",   x0 + 8, y0 + 132, "P/L   : --", clrWhite);
   MakePanelLabel(UI_PREFIX + "L_RISK", x0 + 8, y0 + 150, "Risk  : --", clrSilver);
   MakePanelLabel(UI_PREFIX + "L_SET",  x0 + 8, y0 + 168, "Setup : Bekleniyor", clrSilver);

   // Aksiyon Butonlari
   MakePanelButton(UI_PREFIX + "BTN_EXEC",  x0 + 8,   y0 + 196, 134, 26, "EXEC SETUP", C'21,101,192', clrWhite);
   MakePanelButton(UI_PREFIX + "BTN_CLOSE", x0 + 148, y0 + 196, 134, 26, "CLOSE ALL",  C'165,42,42',  clrWhite);

   g_panelCreated = true;
   UpdatePanel();
  }

void SetBtnColor(const string btn, const bool active, const color actBg)
  {
   ObjectSetInteger(0, UI_PREFIX + btn, OBJPROP_BGCOLOR, active ? actBg : C'35,42,54');
  }

void UpdatePanel()
  {
   if(!InpShowPanel || (g_isTester && !g_isVisualTester))
      return;
   if(!g_panelCreated)
      CreatePanel();

   datetime now = TimeCurrent();
   if(g_lastPanelUpdate > 0 && (now - g_lastPanelUpdate) < 1)
      return;
   g_lastPanelUpdate = now;

   SetBtnColor("M_AUTO",  g_opMode == MODE_AUTO_FULL,      C'22,130,90');
   SetBtnColor("M_SEMI",  g_opMode == MODE_SEMI_AUTO_BIAS, C'21,101,192');
   SetBtnColor("M_ALERT", g_opMode == MODE_ALERT_MANUAL,   C'180,105,14');

   SetBtnColor("B_LONG",  g_manualBias == BIAS_LONG,  C'22,130,90');
   SetBtnColor("B_SHORT", g_manualBias == BIAS_SHORT, C'180,50,50');
   SetBtnColor("B_BOTH",  g_manualBias == BIAS_BOTH,  C'21,101,192');
   SetBtnColor("B_PAUSE", g_manualBias == BIAS_PAUSE, C'100,100,110');

   string profStr = (g_activeProfile == PROFILE_XAU_SNIPER)    ? "XAU_M5_SNIPER"
                  : (g_activeProfile == PROFILE_XAU_M15_SWEEP) ? "XAU_M15_SWEEP"
                  : (g_activeProfile == PROFILE_XAU_M15_H1OB)  ? "XAU_M15_H1OB"
                  : ((g_activeProfile == PROFILE_NQ_ORB)       ? "NQ_M15_ORB" : "FX_M15_SWEEP");
   string eodTag = ShouldUseDailyEOD() ? "Gunluk EOD" : "Cuma EOD";

   double dPL = 0.0, dLoss = 0.0, totDD = 0.0;
   ComputePropMetrics(dPL, dLoss, totDD);

   string statStr = "AKTIF (HAZIR)";
   color  statCol = clrLimeGreen;
   if(g_propTotalLocked || g_propDailyHardLocked) { statStr = "KILL-SWITCH KILITLI"; statCol = clrRed; }
   else if(g_propDailySoftLocked)                 { statStr = "GUNLUK SOFT LIMIT"; statCol = clrOrange; }
   else if(g_newsBlocked)                         { statStr = "HABER: " + g_newsBlockReason; statCol = clrOrange; }
   else if(g_opMode != MODE_AUTO_FULL && g_manualBias == BIAS_PAUSE) { statStr = "MANUEL DURAKLATILDI"; statCol = clrSilver; }
   else if(TimeCurrent() <= g_armedBullUntilTime) { statStr = "ARMED ALIS (M5 POI)"; statCol = clrAqua; }
   else if(TimeCurrent() <= g_armedBearUntilTime) { statStr = "ARMED SATIS (M5 POI)"; statCol = clrOrange; }

   ObjectSetString(0, UI_PREFIX + "L_PROF", OBJPROP_TEXT, "Profil: " + profStr + " | " + eodTag);
   ObjectSetString(0, UI_PREFIX + "L_STAT", OBJPROP_TEXT, "Durum : " + statStr);
   ObjectSetInteger(0, UI_PREFIX + "L_STAT", OBJPROP_COLOR, statCol);
   ObjectSetString(0, UI_PREFIX + "L_HTF",  OBJPROP_TEXT, g_htfStatusText);
   ObjectSetString(0, UI_PREFIX + "L_DD",   OBJPROP_TEXT,
                   StringFormat("Gun: %+.2f%% | DD: -%.2f%% / -%.1f%%", dPL, totDD, InpPropMaxTotalDDPct));
   ObjectSetString(0, UI_PREFIX + "L_RISK", OBJPROP_TEXT,
                   StringFormat("Risk: %.2f%% | Acik: %.2f%% | Poz:%d",
                                GetEffectiveRiskPercent(), GetAccountOpenRiskPct(), CountSymbolBotPositions()));

   string setStr = g_alertSetup.active
                   ? StringFormat("Setup : %s %s @ %.*f (ONAY BEKLER)", g_alertSetup.tag,
                                  (g_alertSetup.isBuy ? "BUY" : "SELL"), _Digits, g_alertSetup.entryPrice)
                   : "Setup : Yok";
   ObjectSetString(0, UI_PREFIX + "L_SET", OBJPROP_TEXT, setStr);
   ObjectSetInteger(0, UI_PREFIX + "L_SET", OBJPROP_COLOR, g_alertSetup.active ? clrGold : clrSilver);
   ChartRedraw(0);
  }

void OnChartEvent(const int id, const long &lparam, const double &dparam, const string &sparam)
  {
   if(id != CHARTEVENT_OBJECT_CLICK || StringFind(sparam, UI_PREFIX) != 0)
      return;

   ObjectSetInteger(0, sparam, OBJPROP_STATE, false);

   if(sparam == UI_PREFIX + "M_AUTO")       { g_opMode = MODE_AUTO_FULL;      SavePanelState(); }
   else if(sparam == UI_PREFIX + "M_SEMI")  { g_opMode = MODE_SEMI_AUTO_BIAS; SavePanelState(); }
   else if(sparam == UI_PREFIX + "M_ALERT") { g_opMode = MODE_ALERT_MANUAL;   SavePanelState(); }
   else if(sparam == UI_PREFIX + "B_LONG")  { g_manualBias = BIAS_LONG;       SavePanelState(); }
   else if(sparam == UI_PREFIX + "B_SHORT") { g_manualBias = BIAS_SHORT;      SavePanelState(); }
   else if(sparam == UI_PREFIX + "B_BOTH")  { g_manualBias = BIAS_BOTH;       SavePanelState(); }
   else if(sparam == UI_PREFIX + "B_PAUSE") { g_manualBias = BIAS_PAUSE;      SavePanelState(); }
   else if(sparam == UI_PREFIX + "BTN_EXEC")
     {
      if(g_alertSetup.active && IsPropEntryAllowed())
        {
         if(ExecuteSetupOrder(g_alertSetup))
            g_alertSetup.active = false;
        }
     }
   else if(sparam == UI_PREFIX + "BTN_CLOSE")
     {
      CloseAllBotTradesOnKill(false);
      g_alertSetup.active = false;
      ObjectsDeleteAll(0, PREV_PREFIX);
     }

   g_lastPanelUpdate = 0;
   UpdatePanel();
  }

//+------------------------------------------------------------------+
//| OnTick Ana Dongu                                                 |
//+------------------------------------------------------------------+
void OnTick()
  {
   MqlDateTime dt;
   TimeCurrent(dt);

   UpdateAndCheckPropGuard(dt);
   ManagePendingOrders(dt);
   ManageOpenPositions(dt);

   bool h4Bull = false, h4Bear = false, d1Bull = false, d1Bear = false, adxBuy = false, adxSell = false;
   ComputeHTFContext(h4Bull, h4Bear, d1Bull, d1Bear, adxBuy, adxSell);
   UpdatePanel();

   int botPos = CountSymbolBotPositions();
   int botOrd = CountSymbolBotOrders();
   if(botPos == 0 && ArraySize(g_posStates) > 0)
      ArrayResize(g_posStates, 0);

   datetime currentBarTime = iTime(_Symbol, g_signalTF, 0);
   if(currentBarTime <= 0 || currentBarTime == g_lastProcessedBar)
      return;

   if(!IsPropEntryAllowed() || IsNewEntryTimeBlocked(currentBarTime))
     {
      g_lastProcessedBar = currentBarTime;
      return;
     }

   if(InpOnePositionAtTime && (botPos + botOrd) > 0)
     {
      g_lastProcessedBar = currentBarTime;
      return;
     }

   if(InpUsePropGuard)
     {
      if(InpMaxAccountPositions > 0 && PositionsTotal() >= InpMaxAccountPositions)
        {
         g_lastProcessedBar = currentBarTime;
         return;
        }
      double nextR = GetEffectiveRiskPercent();
      if(InpMaxAccountOpenRiskPct > 0.0 && (GetAccountOpenRiskPct() + nextR) > (InpMaxAccountOpenRiskPct + 1e-6))
        {
         g_lastProcessedBar = currentBarTime;
         return;
        }
     }

   if(IsBlockedByNews())
     {
      g_lastProcessedBar = currentBarTime;
      return;
     }

   double atr1 = GetBufVal(g_sigAtrHandle, 0, 1);
   if(atr1 <= 0.0)
      return;

   if(!IsSpreadAcceptable(atr1))
     {
      if((TimeCurrent() - currentBarTime) > InpSpreadRetrySec)
         g_lastProcessedBar = currentBarTime;
      return;
     }

   g_lastProcessedBar = currentBarTime;

   datetime bar1Time = iTime(_Symbol, g_signalTF, 1);
   if(bar1Time <= 0) return;
   g_v7LastBarTime = bar1Time;

   if(IsXauM15V7Profile())
     {
      int h4b = GetClosedHtfBias(PERIOD_H4, bar1Time, g_h4Ema20Handle, g_h4Ema50Handle);
      int h1b = GetClosedHtfBias(PERIOD_H1, bar1Time, g_h1Ema20Handle, g_h1Ema50Handle);
      string s4 = (h4b == 1) ? "BULL" : ((h4b == -1) ? "BEAR" : "FLAT");
      string s1 = (h1b == 1) ? "BULL" : ((h1b == -1) ? "BEAR" : "FLAT");
      g_htfStatusText = StringFormat("H4:%s | H1:%s | V7 M15", s4, s1);
     }

   MqlDateTime bar1Dt;
   TimeToStruct(bar1Time, bar1Dt);
   MqlDateTime dayDt = bar1Dt;
   dayDt.hour = 0; dayDt.min = 0; dayDt.sec = 0;
   datetime dayStart = StructToTime(dayDt);

   if(dayStart != g_sessionDay)
     {
      g_sessionDay         = dayStart;
      g_ldnTradesToday     = 0;
      g_nyTradesToday      = 0;
      g_dayTradesToday     = 0;
      g_armedBullUntilTime = 0;
      g_armedBearUntilTime = 0;
     }

   if(g_activeProfile == PROFILE_XAU_SNIPER)
      EvaluateXauSniper(bar1Time, bar1Dt, dayStart, atr1, h4Bull, h4Bear);
   else if(g_activeProfile == PROFILE_XAU_M15_SWEEP)
      EvaluateXauM15Sweep(bar1Time);
   else if(g_activeProfile == PROFILE_XAU_M15_H1OB)
      EvaluateXauM15H1Ob(bar1Time);
   else if(g_activeProfile == PROFILE_NQ_ORB)
      EvaluateNqOrb(bar1Time, bar1Dt, dayStart, atr1, d1Bull, d1Bear);
   else
      EvaluateFxSweep(bar1Time, bar1Dt, dayStart, atr1, adxBuy, adxSell);

   g_lastPanelUpdate = 0;
   UpdatePanel();
  }
//+------------------------------------------------------------------+
