//+------------------------------------------------------------------+
//| Tarih / Saat: 2026-11-27 15:52 (+03:00)                          |
//|                                   SMC_Visual_Indicator_V1.mq5    |
//| V3.00: ICT Killzones + Opens/Timestamps + AMD + Clean SMC Suite  |
//+------------------------------------------------------------------+
#property copyright "SMC Visual Suite V3"
#property version   "3.00"
#property indicator_chart_window
#property indicator_buffers 2
#property indicator_plots   2

//--- Plot 0: Bullish SSL Sweep Oku
#property indicator_label1  "SSL Sweep (Bull)"
#property indicator_type1   DRAW_ARROW
#property indicator_color1  clrMediumSeaGreen
#property indicator_style1  STYLE_SOLID
#property indicator_width1  1

//--- Plot 1: Bearish BSL Sweep Oku
#property indicator_label2  "BSL Sweep (Bear)"
#property indicator_type2   DRAW_ARROW
#property indicator_color2  clrTomato
#property indicator_style2  STYLE_SOLID
#property indicator_width2  1

//+------------------------------------------------------------------+
//| KULLANICI GİRDİLERİ                                              |
//+------------------------------------------------------------------+
input group "1. Genel & Performans"
input int    InpLookbackBars     = 450;   // Tarihsel Analiz Mum Sayısı
input int    InpMaxKzDays        = 5;     // Ekranda Gösterilecek Son Gün Sayısı

input group "2. ICT Killzone Kutuları & Likidite (Sunucu Saati)"
input bool   InpShowKillzones    = true;  // Fiyata Oturan Killzone Kutularını Göster
input bool   InpShowSessionLines = true;  // Killzone High/Low Çizgilerini Uzat
input int    InpAsiaStartHour    = 0;     // ASIA Başlangıç Saati (Sunucu)
input int    InpAsiaEndHour      = 8;     // ASIA Bitiş Saati (Sunucu)
input int    InpLondonStartHour  = 9;     // LNDN Başlangıç Saati (Sunucu)
input int    InpLondonEndHour    = 12;    // LNDN Bitiş Saati (Sunucu)
input int    InpNYAMStartHour    = 15;    // NYAM Başlangıç Saati (Sunucu)
input int    InpNYAMEndHour      = 17;    // NYAM Bitiş Saati (Sunucu)
input int    InpNYPMStartHour    = 20;    // NYPM Başlangıç Saati (Sunucu)
input int    InpNYPMEndHour      = 22;    // NYPM Bitiş Saati (Sunucu)

input group "3. HTF Likidite Pivotları (PD / PW / PM)"
input bool   InpShowPD           = true;  // PDH / PDL (Önceki Gün) Göster
input bool   InpShowPW           = true;  // PWH / PWL (Önceki Hafta) Göster
input bool   InpShowPM           = true;  // PMH / PML (Önceki Ay) Göster
input bool   InpShowMid          = true;  // Orta Noktaları (PDM / PWM / PMM) Göster

input group "4. Piyasa Yapısı (BOS / CHoCH & Swing)"
input bool   InpShowSwg          = true;  // Ana Yapı Kırılımları (BOS / CHoCH)
input int    InpSwingLen         = 10;    // Ana Swing Periyodu
input bool   InpShowInternal     = true;  // İç Yapı Kırılımları (iBOS / iCHoCH)
input int    InpIntSwingLen      = 3;     // İç Yapı Periyodu
input bool   InpShowHL           = true;  // Swing Etiketleri (HH / HL / LH / LL)

input group "5. Likidite Süpürmesi (LQ Sweep)"
input bool   InpShowSweeps       = true;  // Minimalist Sweep İşaretleri (BSL / SSL)
input double InpMinBodyATR       = 0.25;  // Min Sweep Gövde Gücü (ATR Çarpanı)
input int    InpSweepCooldown    = 5;     // Aynı Yönde Sweep Bekleme (Mum)

input group "6. FVG / Otomatik iFVG & Order Block (Temiz Görünüm)"
input bool   InpShowFVG          = true;  // Aktif FVG Kutularını Göster
input bool   InpShowIFVG         = true;  // Kırılan FVG -> iFVG Dönüşümü
input bool   InpFvgDynamicShrink = true;  // FVG Dinamik Daraltma (Dolan Kısmı Kırp)
input bool   InpShowFvgCE        = true;  // FVG %50 Orta Çizgisi (CE)
input bool   InpHideMitigated    = true;  // Mitige Olan Kutuları Kaldır
input double InpMinFVG_ATR       = 0.40;  // Min FVG Boyutu (ATR Çarpanı)
input int    InpMaxActiveFVG     = 3;     // Ekrandaki Maks Aktif FVG / iFVG
input bool   InpShowOB           = true;  // Order Block Kutularını Göster
input double InpOBDispATR        = 0.80;  // OB İçin Min Displacement (ATR)
input int    InpMaxActiveOB      = 2;     // Ekrandaki Maks Aktif OB

input group "7. AMD / Power of 3 (A -> M -> D)"
input bool   InpShowAMD          = true;  // AMD (A -> M -> D) Etiketleri & Durumu
input bool   InpShowAmdTarget    = true;  // Aktif Gün Dağıtım Hedef Çizgisi (DOL)

input group "8. Panel & Uyarılar"
input bool   InpShowPanel        = true;  // Sağ Üst ICT Özet Panelini Göster
input bool   InpEnableAlerts     = false; // Kapanan Mumda Pop-Up Alarm Ver

input group "9. Açılış Fiyatları & Zaman Çizgileri (Aktif Gün)"
input bool   InpShowOpenPrices   = true;  // Günlük Açılış Fiyatı Çizgileri (Midnight & NY)
input bool   InpShowTimestamps   = true;  // Dikey Zaman Çizgileri (Timestamps)
input int    InpOpen1Hour        = 0;     // 1. Açılış Saati (Sunucu - Midnight)
input int    InpOpen2Hour        = 16;    // 2. Açılış Saati (Sunucu - NY Open)
input int    InpOpen2Min         = 30;    // 2. Açılış Dakikası (Sunucu - NY Open)

//+------------------------------------------------------------------+
//| VERİ YAPILARI                                                    |
//+------------------------------------------------------------------+
struct KzState
  {
   string   tag;
   color    col;
   color    fillCol;
   int      startH;
   int      endH;
   bool     inBox;
   datetime boxT1;
   double   hi;
   double   lo;
   datetime hiTime;
   datetime loTime;
   bool     hiSwept;
   bool     loSwept;
   double   lastRng;
   int      totSess;
   int      hiSwpCnt;
   int      loSwpCnt;
   bool     cntHi;
   bool     cntLo;
   int      uid;
  };

struct FvgZone
  {
   int      id;
   datetime tLeft;
   double   top;
   double   bot;
   double   origTop;
   double   origBot;
   bool     isBull;
   int      state; // 0 = FVG, 1 = iFVG
  };

struct ObZone
  {
   int      id;
   datetime tLeft;
   double   top;
   double   bot;
   bool     isBull;
  };

struct PivotPoint
  {
   int      bar;
   datetime time;
   double   price;
   bool     broken;
   bool     swept;
  };

//+------------------------------------------------------------------+
//| GLOBAL DEĞİŞKENLER                                               |
//+------------------------------------------------------------------+
double   g_bullSweepBuf[];
double   g_bearSweepBuf[];
double   g_atrBuf[];
int      g_atrHandle = INVALID_HANDLE;
int      g_lastBars  = 0;
int      g_barSec    = 900;
string   g_prefix    = "SMCVIS_";

// Koyu Arka Plan Uyumlu ICT Renk Paleti
color C_KZ_ASIA_BG   = C'20,38,76';
color C_KZ_LNDN_BG   = C'78,24,32';
color C_KZ_NYAM_BG   = C'14,62,56';
color C_KZ_NYPM_BG   = C'58,22,74';

color C_BULL_FVG_BG  = C'14,58,48';
color C_BEAR_FVG_BG  = C'78,24,30';
color C_BULL_IFVG_BG = C'14,72,88';
color C_BEAR_IFVG_BG = C'92,52,14';
color C_BULL_OB_BG   = C'22,48,104';
color C_BEAR_OB_BG   = C'68,22,88';
color C_MIT_BG       = C'40,42,46';

//+------------------------------------------------------------------+
//| ÇİZİM YARDIMCILARI                                               |
//+------------------------------------------------------------------+
void CreateRect(const string name, datetime t1, double p1, datetime t2, double p2,
                color fillCol, color borderCol, ENUM_LINE_STYLE style, int width, const string tip)
  {
   if(ObjectFind(0, name) >= 0)
      ObjectDelete(0, name);
   if(!ObjectCreate(0, name, OBJ_RECTANGLE, 0, t1, p1, t2, p2))
      return;
   ObjectSetInteger(0, name, OBJPROP_COLOR, borderCol);
   ObjectSetInteger(0, name, OBJPROP_BGCOLOR, fillCol);
   ObjectSetInteger(0, name, OBJPROP_STYLE, style);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, width);
   ObjectSetInteger(0, name, OBJPROP_FILL, true);
   ObjectSetInteger(0, name, OBJPROP_BACK, true);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, true);
   ObjectSetString(0, name, OBJPROP_TOOLTIP, tip);
  }

void CreateTrendLine(const string name, datetime t1, double p1, datetime t2, double p2,
                     color col, ENUM_LINE_STYLE style, int width, const string tip)
  {
   if(ObjectFind(0, name) >= 0)
      ObjectDelete(0, name);
   if(!ObjectCreate(0, name, OBJ_TREND, 0, t1, p1, t2, p2))
      return;
   ObjectSetInteger(0, name, OBJPROP_COLOR, col);
   ObjectSetInteger(0, name, OBJPROP_STYLE, style);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, width);
   ObjectSetInteger(0, name, OBJPROP_RAY_RIGHT, false);
   ObjectSetInteger(0, name, OBJPROP_BACK, false);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, true);
   ObjectSetString(0, name, OBJPROP_TOOLTIP, tip);
  }

void CreateChartText(const string name, datetime t, double p, const string txt,
                     color col, int fontSize, ENUM_ANCHOR_POINT anchor)
  {
   if(ObjectFind(0, name) >= 0)
      ObjectDelete(0, name);
   if(!ObjectCreate(0, name, OBJ_TEXT, 0, t, p))
      return;
   ObjectSetString(0, name, OBJPROP_TEXT, txt);
   ObjectSetString(0, name, OBJPROP_FONT, "Consolas");
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, fontSize);
   ObjectSetInteger(0, name, OBJPROP_COLOR, col);
   ObjectSetInteger(0, name, OBJPROP_ANCHOR, anchor);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, true);
  }

void CreateVLine(const string name, datetime t, color col, const string tip)
  {
   if(ObjectFind(0, name) >= 0)
      ObjectDelete(0, name);
   if(!ObjectCreate(0, name, OBJ_VLINE, 0, t, 0.0))
      return;
   ObjectSetInteger(0, name, OBJPROP_COLOR, col);
   ObjectSetInteger(0, name, OBJPROP_STYLE, STYLE_DOT);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, 1);
   ObjectSetInteger(0, name, OBJPROP_BACK, true);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, true);
   ObjectSetString(0, name, OBJPROP_TOOLTIP, tip);
  }

void CreateHudLabel(const string name, int xDist, int yDist, const string txt, color col, int fontSize)
  {
   if(ObjectFind(0, name) >= 0)
      ObjectDelete(0, name);
   if(!ObjectCreate(0, name, OBJ_LABEL, 0, 0, 0))
      return;
   ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_RIGHT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_ANCHOR, ANCHOR_LEFT_UPPER);
   ObjectSetInteger(0, name, OBJPROP_XDISTANCE, xDist);
   ObjectSetInteger(0, name, OBJPROP_YDISTANCE, yDist);
   ObjectSetString(0, name, OBJPROP_TEXT, txt);
   ObjectSetString(0, name, OBJPROP_FONT, "Consolas");
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, fontSize);
   ObjectSetInteger(0, name, OBJPROP_COLOR, col);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, true);
  }

string PctStr(int num, int den)
  {
   if(den <= 0)
      return "0%";
   return IntegerToString((int)MathRound(100.0 * (double)num / (double)den)) + "%";
  }

void DrawHudPanel(const KzState &kz[], double pdRng, double pwRng, double pmRng,
                  int swgTrend, int intTrend, int fvgCnt, int obCnt,
                  int amdPhase, int amdBias, double amdTargetPx)
  {
   string bgName = g_prefix + "HUD_BG";
   if(ObjectFind(0, bgName) >= 0)
      ObjectDelete(0, bgName);

   if(ObjectCreate(0, bgName, OBJ_RECTANGLE_LABEL, 0, 0, 0))
     {
      ObjectSetInteger(0, bgName, OBJPROP_CORNER, CORNER_RIGHT_UPPER);
      ObjectSetInteger(0, bgName, OBJPROP_XDISTANCE, 258);
      ObjectSetInteger(0, bgName, OBJPROP_YDISTANCE, 14);
      ObjectSetInteger(0, bgName, OBJPROP_XSIZE, 246);
      ObjectSetInteger(0, bgName, OBJPROP_YSIZE, 194);
      ObjectSetInteger(0, bgName, OBJPROP_BGCOLOR, C'15,19,26');
      ObjectSetInteger(0, bgName, OBJPROP_BORDER_TYPE, BORDER_FLAT);
      ObjectSetInteger(0, bgName, OBJPROP_COLOR, C'68,76,92');
      ObjectSetInteger(0, bgName, OBJPROP_SELECTABLE, false);
      ObjectSetInteger(0, bgName, OBJPROP_HIDDEN, true);
     }

   int xLeft = 248;
   CreateHudLabel(g_prefix + "HUD_HDR", xLeft, 20, "KZ     Range      Hi%  Lo%", clrSilver, 8);
   for(int k = 0; k < 4; k++)
     {
      string rngStr = (kz[k].lastRng > 0.0) ? DoubleToString(kz[k].lastRng, _Digits) : "-";
      string line = StringFormat("%-5s %-10s %4s %4s", kz[k].tag, rngStr,
                                 PctStr(kz[k].hiSwpCnt, kz[k].totSess),
                                 PctStr(kz[k].loSwpCnt, kz[k].totSess));
      CreateHudLabel(g_prefix + "HUD_K" + IntegerToString(k), xLeft, 38 + k * 16, line, kz[k].col, 8);
     }

   string pdStr = (pdRng > 0.0) ? DoubleToString(pdRng, _Digits) : "-";
   string pwStr = (pwRng > 0.0) ? DoubleToString(pwRng, _Digits) : "-";
   string pmStr = (pmRng > 0.0) ? DoubleToString(pmRng, _Digits) : "-";
   CreateHudLabel(g_prefix + "HUD_PD", xLeft, 106, StringFormat("PD    %-10s", pdStr), clrCornflowerBlue, 8);
   CreateHudLabel(g_prefix + "HUD_PW", xLeft, 122, StringFormat("PW    %-10s", pwStr), clrMediumSeaGreen, 8);
   CreateHudLabel(g_prefix + "HUD_PM", xLeft, 138, StringFormat("PM    %-10s", pmStr), clrTomato, 8);

   string sTxt = (swgTrend == 1) ? "BULL" : (swgTrend == -1) ? "BEAR" : "NOTR";
   string iTxt = (intTrend == 1) ? "BULL" : (intTrend == -1) ? "BEAR" : "NOTR";
   color  sCol = (swgTrend == 1) ? clrMediumSeaGreen : (swgTrend == -1) ? clrTomato : clrSilver;
   CreateHudLabel(g_prefix + "HUD_SMC", xLeft, 160,
                  StringFormat("SMC Sw:%s In:%s  F/O:%d/%d", sTxt, iTxt, fvgCnt, obCnt), sCol, 8);

   string amdTxt = (amdPhase == 1) ? "A:Konsol" :
                   (amdPhase == 2) ? ((amdBias == 1) ? "M:Tuzak v" : "M:Tuzak ^") :
                   (amdPhase == 3) ? ((amdBias == 1) ? "D:Long ^"  : "D:Short v") : "Bekliyor";
   color amdCol  = (amdPhase == 1) ? clrCornflowerBlue :
                   (amdPhase == 2) ? clrOrange :
                   (amdPhase == 3) ? ((amdBias == 1) ? clrLime : clrTomato) : clrSilver;
   string tgtStr = (amdTargetPx > 0.0) ? DoubleToString(amdTargetPx, _Digits) : "-";
   CreateHudLabel(g_prefix + "HUD_AMD", xLeft, 178,
                  StringFormat("AMD %-10s Hedef:%s", amdTxt, tgtStr), amdCol, 8);
  }

//+------------------------------------------------------------------+
//| ZAMAN & PİVOT YARDIMCILARI                                       |
//+------------------------------------------------------------------+
bool IsInHourWindow(int hourVal, int startH, int endH)
  {
   if(startH < endH)
      return (hourVal >= startH && hourVal < endH);
   if(startH > endH)
      return (hourVal >= startH || hourVal < endH);
   return false;
  }

bool IsConfirmedPivotHigh(const double &high[], int pivotBar, int len, int maxIdx)
  {
   if(pivotBar - len < 0 || pivotBar + len > maxIdx)
      return false;
   double val = high[pivotBar];
   for(int k = 1; k <= len; k++)
     {
      if(high[pivotBar - k] >= val || high[pivotBar + k] > val)
         return false;
     }
   return true;
  }

bool IsConfirmedPivotLow(const double &low[], int pivotBar, int len, int maxIdx)
  {
   if(pivotBar - len < 0 || pivotBar + len > maxIdx)
      return false;
   double val = low[pivotBar];
   for(int k = 1; k <= len; k++)
     {
      if(low[pivotBar - k] <= val || low[pivotBar + k] < val)
         return false;
     }
   return true;
  }

void RemoveFvgAt(FvgZone &arr[], int idx)
  {
   int sz = ArraySize(arr);
   for(int k = idx; k < sz - 1; k++)
      arr[k] = arr[k + 1];
   ArrayResize(arr, sz - 1);
  }

void RemoveObAt(ObZone &arr[], int idx)
  {
   int sz = ArraySize(arr);
   for(int k = idx; k < sz - 1; k++)
      arr[k] = arr[k + 1];
   ArrayResize(arr, sz - 1);
  }

bool HasFvgOverlap(const FvgZone &arr[], double topP, double botP, bool bullDir)
  {
   int sz = ArraySize(arr);
   for(int idx = 0; idx < sz; idx++)
     {
      if(arr[idx].isBull != bullDir)
         continue;
      double ov   = MathMin(arr[idx].top, topP) - MathMax(arr[idx].bot, botP);
      double minH = MathMin(arr[idx].top - arr[idx].bot, topP - botP);
      if(ov > 0.0 && minH > 0.0 && ov >= 0.45 * minH)
         return true;
     }
   return false;
  }

void DrawHTFSet(const string tag, datetime startT, datetime endT, double hi, double lo, color col, bool showMid)
  {
   CreateTrendLine(g_prefix + tag + "H", startT, hi, endT, hi, col, STYLE_DOT, 1, tag + "H");
   CreateChartText(g_prefix + tag + "HT", endT, hi, tag + "H", col, 7, ANCHOR_LEFT);
   CreateTrendLine(g_prefix + tag + "L", startT, lo, endT, lo, col, STYLE_DOT, 1, tag + "L");
   CreateChartText(g_prefix + tag + "LT", endT, lo, tag + "L", col, 7, ANCHOR_LEFT);
   if(showMid)
     {
      double mid = (hi + lo) * 0.5;
      CreateTrendLine(g_prefix + tag + "M", startT, mid, endT, mid, col, STYLE_DOT, 1, tag + "M");
      CreateChartText(g_prefix + tag + "MT", endT, mid, tag + "M", col, 7, ANCHOR_LEFT);
     }
  }

//+------------------------------------------------------------------+
//| BAŞLATMA & KAPATMA                                               |
//+------------------------------------------------------------------+
int OnInit()
  {
   SetIndexBuffer(0, g_bullSweepBuf, INDICATOR_DATA);
   SetIndexBuffer(1, g_bearSweepBuf, INDICATOR_DATA);

   PlotIndexSetInteger(0, PLOT_ARROW, 233);
   PlotIndexSetInteger(1, PLOT_ARROW, 234);
   PlotIndexSetDouble(0, PLOT_EMPTY_VALUE, EMPTY_VALUE);
   PlotIndexSetDouble(1, PLOT_EMPTY_VALUE, EMPTY_VALUE);

   ArraySetAsSeries(g_bullSweepBuf, false);
   ArraySetAsSeries(g_bearSweepBuf, false);
   ArraySetAsSeries(g_atrBuf, false);

   g_atrHandle = iATR(_Symbol, _Period, 14);
   if(g_atrHandle == INVALID_HANDLE)
     {
      Print("[SMC Visual V2] ATR olusturulamadi!");
      return INIT_FAILED;
     }

   g_barSec   = MathMax(PeriodSeconds(_Period), 60);
   g_lastBars = 0;

   IndicatorSetString(INDICATOR_SHORTNAME, "ICT Killzones + Clean SMC Pro V3");
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   ObjectsDeleteAll(0, g_prefix);
   if(g_atrHandle != INVALID_HANDLE)
     {
      IndicatorRelease(g_atrHandle);
      g_atrHandle = INVALID_HANDLE;
     }
   ChartRedraw(0);
  }

//+------------------------------------------------------------------+
//| ANA HESAPLAMA (SADECE YENİ BARDA TEMİZ YENİDEN ÇİZİM)            |
//+------------------------------------------------------------------+
int OnCalculate(const int rates_total,
                const int prev_calculated,
                const datetime &time[],
                const double &open[],
                const double &high[],
                const double &low[],
                const double &close[],
                const long &tick_volume[],
                const long &volume[],
                const int &spread[])
  {
   int minBarsNeeded = MathMax(InpSwingLen * 2 + 10, 35);
   if(rates_total < minBarsNeeded)
      return 0;

   if(prev_calculated > 0 && rates_total == g_lastBars)
      return rates_total;

   bool isNewLiveBar = (prev_calculated > 0 && rates_total > g_lastBars);
   g_lastBars = rates_total;

   ArraySetAsSeries(g_bullSweepBuf, false);
   ArraySetAsSeries(g_bearSweepBuf, false);
   ArraySetAsSeries(g_atrBuf, false);

   int copiedAtr = CopyBuffer(g_atrHandle, 0, 0, rates_total, g_atrBuf);
   if(copiedAtr < rates_total)
      return 0;

   ArrayInitialize(g_bullSweepBuf, EMPTY_VALUE);
   ArrayInitialize(g_bearSweepBuf, EMPTY_VALUE);
   ObjectsDeleteAll(0, g_prefix);

   int startBar      = MathMax(InpSwingLen * 2 + 3, rates_total - InpLookbackBars);
   int lastClosedBar = rates_total - 2;
   datetime futureEnd = time[rates_total - 1] + (datetime)(g_barSec * 6);
   datetime minKzDrawTime = time[rates_total - 1] - (datetime)(InpMaxKzDays * 86400);

   // 4 Killzone State Başlatma
   KzState kz[4];
   kz[0].tag = "ASIA"; kz[0].col = clrCornflowerBlue;  kz[0].fillCol = C_KZ_ASIA_BG; kz[0].startH = InpAsiaStartHour;   kz[0].endH = InpAsiaEndHour;
   kz[1].tag = "LNDN"; kz[1].col = clrTomato;          kz[1].fillCol = C_KZ_LNDN_BG; kz[1].startH = InpLondonStartHour; kz[1].endH = InpLondonEndHour;
   kz[2].tag = "NYAM"; kz[2].col = clrMediumSeaGreen;  kz[2].fillCol = C_KZ_NYAM_BG; kz[2].startH = InpNYAMStartHour;   kz[2].endH = InpNYAMEndHour;
   kz[3].tag = "NYPM"; kz[3].col = clrOrchid;          kz[3].fillCol = C_KZ_NYPM_BG; kz[3].startH = InpNYPMStartHour;   kz[3].endH = InpNYPMEndHour;
   for(int k = 0; k < 4; k++)
     {
      kz[k].inBox = false; kz[k].boxT1 = 0; kz[k].hi = -1.0; kz[k].lo = -1.0;
      kz[k].hiTime = 0; kz[k].loTime = 0; kz[k].hiSwept = true; kz[k].loSwept = true;
      kz[k].lastRng = 0.0; kz[k].totSess = 0; kz[k].hiSwpCnt = 0; kz[k].loSwpCnt = 0;
      kz[k].cntHi = false; kz[k].cntLo = false; kz[k].uid = 0;
     }

   // Yapı (Swing & Internal) Takibi
   PivotPoint lastSwgHi; lastSwgHi.bar = -1; lastSwgHi.price = 0; lastSwgHi.broken = true; lastSwgHi.swept = true;
   PivotPoint lastSwgLo; lastSwgLo.bar = -1; lastSwgLo.price = 0; lastSwgLo.broken = true; lastSwgLo.swept = true;
   double prevSwgHiPx = -1.0, prevSwgLoPx = -1.0;
   int    swgTrend    = 0;

   PivotPoint lastIntHi; lastIntHi.bar = -1; lastIntHi.price = 0; lastIntHi.broken = true; lastIntHi.swept = true;
   PivotPoint lastIntLo; lastIntLo.bar = -1; lastIntLo.price = 0; lastIntLo.broken = true; lastIntLo.swept = true;
   int    intTrend    = 0;

   int    lastBullSwpBar = -999;
   int    lastBearSwpBar = -999;

   FvgZone fvgList[];
   ObZone  obList[];
   int     nextZoneId = 1;
   string  liveBarAlertMsg = "";

   // AMD / Power of 3 Durumu
   int      amdPhase       = 0;
   int      amdBias        = 0;
   bool     amdManipMarked = false;
   bool     amdDistMarked  = false;
   double   amdTargetPx    = 0.0;
   datetime amdDistTime    = 0;
   bool     prevAsiaActive = false;

   for(int i = startBar; i <= lastClosedBar; i++)
     {
      MqlDateTime dt;
      TimeToStruct(time[i], dt);

      // 1. 4 Killzone Güncelleme
      bool sessActive[4];
      for(int k = 0; k < 4; k++)
        {
         sessActive[k] = IsInHourWindow(dt.hour, kz[k].startH, kz[k].endH);
         if(sessActive[k])
           {
            if(!kz[k].inBox)
              {
               // Önceki süpürülmemiş çizgiyi yeni seans başlamadan dondur
               if(InpShowSessionLines && kz[k].uid > 0 && kz[k].hiTime >= minKzDrawTime)
                 {
                  string pTag = g_prefix + kz[k].tag + "_" + IntegerToString(kz[k].uid);
                  if(!kz[k].hiSwept)
                     CreateTrendLine(pTag + "_H", kz[k].hiTime, kz[k].hi, time[i - 1], kz[k].hi, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " High");
                  if(!kz[k].loSwept)
                     CreateTrendLine(pTag + "_L", kz[k].loTime, kz[k].lo, time[i - 1], kz[k].lo, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " Low");
                 }
               kz[k].inBox    = true;
               kz[k].boxT1    = time[i];
               kz[k].hi       = high[i];
               kz[k].lo       = low[i];
               kz[k].hiTime   = time[i];
               kz[k].loTime   = time[i];
               kz[k].hiSwept  = false;
               kz[k].loSwept  = false;
               kz[k].cntHi    = false;
               kz[k].cntLo    = false;
               kz[k].totSess += 1;
               kz[k].uid     += 1;
               kz[k].lastRng  = high[i] - low[i];
              }
            else
              {
               if(high[i] > kz[k].hi) { kz[k].hi = high[i]; kz[k].hiTime = time[i]; }
               if(low[i] < kz[k].lo)  { kz[k].lo = low[i];  kz[k].loTime = time[i]; }
               kz[k].lastRng = kz[k].hi - kz[k].lo;
              }
           }
         else
           {
            if(kz[k].inBox)
              {
               kz[k].inBox = false;
               if(InpShowKillzones && kz[k].boxT1 >= minKzDrawTime)
                  CreateRect(g_prefix + "KZ_" + kz[k].tag + "_" + IntegerToString(kz[k].uid),
                             kz[k].boxT1, kz[k].hi, time[i - 1], kz[k].lo,
                             kz[k].fillCol, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " Killzone");
              }

            if(kz[k].hi > 0.0 && !kz[k].hiSwept && high[i] > kz[k].hi)
              {
               kz[k].hiSwept = true;
               if(!kz[k].cntHi) { kz[k].hiSwpCnt++; kz[k].cntHi = true; }
               if(InpShowSessionLines && kz[k].hiTime >= minKzDrawTime)
                  CreateTrendLine(g_prefix + kz[k].tag + "_" + IntegerToString(kz[k].uid) + "_H",
                                  kz[k].hiTime, kz[k].hi, time[i], kz[k].hi, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " High");
              }
            if(kz[k].lo > 0.0 && !kz[k].loSwept && low[i] < kz[k].lo)
              {
               kz[k].loSwept = true;
               if(!kz[k].cntLo) { kz[k].loSwpCnt++; kz[k].cntLo = true; }
               if(InpShowSessionLines && kz[k].loTime >= minKzDrawTime)
                  CreateTrendLine(g_prefix + kz[k].tag + "_" + IntegerToString(kz[k].uid) + "_L",
                                  kz[k].loTime, kz[k].lo, time[i], kz[k].lo, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " Low");
              }
           }
        }

      // 2. Swing & Internal Pivotlar
      int pivBar = i - InpSwingLen;
      if(pivBar >= startBar)
        {
         if(IsConfirmedPivotHigh(high, pivBar, InpSwingLen, i))
           {
            if(InpShowHL && prevSwgHiPx > 0.0)
              {
               string ht = (high[pivBar] > prevSwgHiPx) ? "HH" : "LH";
               color  hc = (high[pivBar] > prevSwgHiPx) ? clrMediumSeaGreen : clrTomato;
               CreateChartText(g_prefix + "HLH_" + IntegerToString(pivBar), time[pivBar], high[pivBar], ht, hc, 7, ANCHOR_LOWER);
              }
            prevSwgHiPx      = lastSwgHi.bar >= 0 ? lastSwgHi.price : high[pivBar];
            lastSwgHi.bar    = pivBar;
            lastSwgHi.time   = time[pivBar];
            lastSwgHi.price  = high[pivBar];
            lastSwgHi.broken = false;
            lastSwgHi.swept  = false;
           }
         if(IsConfirmedPivotLow(low, pivBar, InpSwingLen, i))
           {
            if(InpShowHL && prevSwgLoPx > 0.0)
              {
               string lt = (low[pivBar] < prevSwgLoPx) ? "LL" : "HL";
               color  lc = (low[pivBar] < prevSwgLoPx) ? clrTomato : clrMediumSeaGreen;
               CreateChartText(g_prefix + "HLL_" + IntegerToString(pivBar), time[pivBar], low[pivBar], lt, lc, 7, ANCHOR_UPPER);
              }
            prevSwgLoPx      = lastSwgLo.bar >= 0 ? lastSwgLo.price : low[pivBar];
            lastSwgLo.bar    = pivBar;
            lastSwgLo.time   = time[pivBar];
            lastSwgLo.price  = low[pivBar];
            lastSwgLo.broken = false;
            lastSwgLo.swept  = false;
           }
        }

      int intPivBar = i - InpIntSwingLen;
      if(intPivBar >= startBar)
        {
         if(IsConfirmedPivotHigh(high, intPivBar, InpIntSwingLen, i))
           {
            lastIntHi.bar = intPivBar; lastIntHi.time = time[intPivBar]; lastIntHi.price = high[intPivBar]; lastIntHi.broken = false;
           }
         if(IsConfirmedPivotLow(low, intPivBar, InpIntSwingLen, i))
           {
            lastIntLo.bar = intPivBar; lastIntLo.time = time[intPivBar]; lastIntLo.price = low[intPivBar]; lastIntLo.broken = false;
           }
        }

      double atr    = (g_atrBuf[i] > 0.0) ? g_atrBuf[i] : (high[i] - low[i]);
      double bodySz = MathAbs(close[i] - open[i]);
      double barRng = high[i] - low[i];

      // 3. Ana BOS / CHoCH + Order Block
      if(lastSwgHi.bar >= 0 && !lastSwgHi.broken && close[i] > lastSwgHi.price)
        {
         bool isCh = (swgTrend == -1);
         string tg = isCh ? "CHoCH" : "BOS";
         color  cl = isCh ? clrLime : clrMediumSeaGreen;
         if(InpShowSwg)
           {
            CreateTrendLine(g_prefix + "BRH_" + IntegerToString(i), lastSwgHi.time, lastSwgHi.price, time[i], lastSwgHi.price, cl, isCh ? STYLE_DASH : STYLE_SOLID, 1, tg);
            CreateChartText(g_prefix + "BRHT_" + IntegerToString(i), time[MathMin(i, (lastSwgHi.bar + i) / 2)], lastSwgHi.price, tg, cl, 7, ANCHOR_LOWER);
           }
         lastSwgHi.broken = true;
         swgTrend         = 1;

         if(InpShowOB && (barRng >= atr * InpOBDispATR || bodySz >= atr * 0.5))
           {
            int obBar = -1;
            for(int k = 1; k <= 15 && (i - k) >= 0; k++)
               if(close[i - k] < open[i - k]) { obBar = i - k; break; }
            if(obBar >= 0)
              {
               int obSz = ArraySize(obList); ArrayResize(obList, obSz + 1);
               obList[obSz].id = nextZoneId++; obList[obSz].tLeft = time[obBar]; obList[obSz].top = high[obBar]; obList[obSz].bot = low[obBar]; obList[obSz].isBull = true;
               if(i == lastClosedBar) liveBarAlertMsg = "Bullish " + tg + " + OB";
              }
           }
        }

      if(lastSwgLo.bar >= 0 && !lastSwgLo.broken && close[i] < lastSwgLo.price)
        {
         bool isChB = (swgTrend == 1);
         string tgB = isChB ? "CHoCH" : "BOS";
         color  clB = isChB ? clrTomato : clrIndianRed;
         if(InpShowSwg)
           {
            CreateTrendLine(g_prefix + "BRL_" + IntegerToString(i), lastSwgLo.time, lastSwgLo.price, time[i], lastSwgLo.price, clB, isChB ? STYLE_DASH : STYLE_SOLID, 1, tgB);
            CreateChartText(g_prefix + "BRLT_" + IntegerToString(i), time[MathMin(i, (lastSwgLo.bar + i) / 2)], lastSwgLo.price, tgB, clB, 7, ANCHOR_UPPER);
           }
         lastSwgLo.broken = true;
         swgTrend         = -1;

         if(InpShowOB && (barRng >= atr * InpOBDispATR || bodySz >= atr * 0.5))
           {
            int obBarB = -1;
            for(int k = 1; k <= 15 && (i - k) >= 0; k++)
               if(close[i - k] > open[i - k]) { obBarB = i - k; break; }
            if(obBarB >= 0)
              {
               int obSz = ArraySize(obList); ArrayResize(obList, obSz + 1);
               obList[obSz].id = nextZoneId++; obList[obSz].tLeft = time[obBarB]; obList[obSz].top = high[obBarB]; obList[obSz].bot = low[obBarB]; obList[obSz].isBull = false;
               if(i == lastClosedBar) liveBarAlertMsg = "Bearish " + tgB + " + OB";
              }
           }
        }

      // 4. İç Yapı (iBOS / iCHoCH) — yalnızca yakın barlarda temiz görünüm için
      if(InpShowInternal && i >= rates_total - 200)
        {
         if(lastIntHi.bar >= 0 && !lastIntHi.broken && close[i] > lastIntHi.price)
           {
            string itg = (intTrend == -1) ? "iCHoCH" : "iBOS";
            CreateTrendLine(g_prefix + "IBRH_" + IntegerToString(i), lastIntHi.time, lastIntHi.price, time[i], lastIntHi.price, C'14,120,90', STYLE_DOT, 1, itg);
            CreateChartText(g_prefix + "IBRHT_" + IntegerToString(i), time[MathMin(i, (lastIntHi.bar + i) / 2)], lastIntHi.price, itg, clrMediumSeaGreen, 6, ANCHOR_LOWER);
            lastIntHi.broken = true;
            intTrend         = 1;
           }
         if(lastIntLo.bar >= 0 && !lastIntLo.broken && close[i] < lastIntLo.price)
           {
            string itgB = (intTrend == 1) ? "iCHoCH" : "iBOS";
            CreateTrendLine(g_prefix + "IBRL_" + IntegerToString(i), lastIntLo.time, lastIntLo.price, time[i], lastIntLo.price, C'145,50,50', STYLE_DOT, 1, itgB);
            CreateChartText(g_prefix + "IBRLT_" + IntegerToString(i), time[MathMin(i, (lastIntLo.bar + i) / 2)], lastIntLo.price, itgB, clrTomato, 6, ANCHOR_UPPER);
            lastIntLo.broken = true;
            intTrend         = -1;
           }
        }
      else
        {
         if(lastIntHi.bar >= 0 && !lastIntHi.broken && close[i] > lastIntHi.price) { lastIntHi.broken = true; intTrend = 1; }
         if(lastIntLo.bar >= 0 && !lastIntLo.broken && close[i] < lastIntLo.price) { lastIntLo.broken = true; intTrend = -1; }
        }

      // 5. Minimalist LQ Sweep
      bool bearCand = (close[i] < open[i]) && ((open[i] - close[i]) >= atr * InpMinBodyATR);
      bool bullCand = (close[i] > open[i]) && ((close[i] - open[i]) >= atr * InpMinBodyATR);

      if(bearCand)
        {
         bool hit = false;
         for(int k = 0; k < 3; k++)
            if(!sessActive[k] && kz[k].hi > 0.0 && high[i] > kz[k].hi && close[i] < kz[k].hi) { hit = true; break; }
         if(!hit && lastSwgHi.bar >= 0 && !lastSwgHi.broken && !lastSwgHi.swept && i > lastSwgHi.bar && high[i] > lastSwgHi.price && close[i] < lastSwgHi.price)
           { hit = true; lastSwgHi.swept = true; }
         if(hit && (i - lastBearSwpBar) >= InpSweepCooldown)
           {
            lastBearSwpBar = i;
            if(InpShowSweeps)
              {
               g_bearSweepBuf[i] = high[i] + atr * 0.20;
               CreateChartText(g_prefix + "BSWT_" + IntegerToString(i), time[i], high[i] + atr * 0.35, "BSL", clrTomato, 7, ANCHOR_LOWER);
              }
            if(i == lastClosedBar) liveBarAlertMsg = "Bearish BSL Sweep";
           }
        }

      if(bullCand)
        {
         bool hitB = false;
         for(int k = 0; k < 3; k++)
            if(!sessActive[k] && kz[k].lo > 0.0 && low[i] < kz[k].lo && close[i] > kz[k].lo) { hitB = true; break; }
         if(!hitB && lastSwgLo.bar >= 0 && !lastSwgLo.broken && !lastSwgLo.swept && i > lastSwgLo.bar && low[i] < lastSwgLo.price && close[i] > lastSwgLo.price)
           { hitB = true; lastSwgLo.swept = true; }
         if(hitB && (i - lastBullSwpBar) >= InpSweepCooldown)
           {
            lastBullSwpBar = i;
            if(InpShowSweeps)
              {
               g_bullSweepBuf[i] = low[i] - atr * 0.20;
               CreateChartText(g_prefix + "SSWT_" + IntegerToString(i), time[i], low[i] - atr * 0.35, "SSL", clrMediumSeaGreen, 7, ANCHOR_UPPER);
              }
            if(i == lastClosedBar) liveBarAlertMsg = "Bullish SSL Sweep";
           }
        }

      // 6. FVG -> Otomatik iFVG (Overlap Filtreli + Dinamik Daraltma)
      bool bullIFVGThisBar = false;
      bool bearIFVGThisBar = false;
      for(int idx = ArraySize(fvgList) - 1; idx >= 0; idx--)
        {
         if(fvgList[idx].state == 0)
           {
            if(fvgList[idx].isBull && close[i] < fvgList[idx].origBot)
              {
               if(InpShowIFVG)
                 {
                  fvgList[idx].state  = 1;
                  fvgList[idx].isBull = false;
                  fvgList[idx].tLeft  = time[i];
                  fvgList[idx].top    = fvgList[idx].origTop;
                  fvgList[idx].bot    = fvgList[idx].origBot;
                  bearIFVGThisBar     = true;
                  if(i == lastClosedBar) liveBarAlertMsg = "Bearish iFVG";
                 }
               else
                 {
                  if(!InpHideMitigated)
                     CreateRect(g_prefix + "MFVG_" + IntegerToString(fvgList[idx].id), fvgList[idx].tLeft, fvgList[idx].top, time[i], fvgList[idx].bot, C_MIT_BG, C_MIT_BG, STYLE_SOLID, 1, "Mitigated FVG");
                  RemoveFvgAt(fvgList, idx);
                 }
              }
            else if(!fvgList[idx].isBull && close[i] > fvgList[idx].origTop)
              {
               if(InpShowIFVG)
                 {
                  fvgList[idx].state  = 1;
                  fvgList[idx].isBull = true;
                  fvgList[idx].tLeft  = time[i];
                  fvgList[idx].top    = fvgList[idx].origTop;
                  fvgList[idx].bot    = fvgList[idx].origBot;
                  bullIFVGThisBar     = true;
                  if(i == lastClosedBar) liveBarAlertMsg = "Bullish iFVG";
                 }
               else
                 {
                  if(!InpHideMitigated)
                     CreateRect(g_prefix + "MFVG_" + IntegerToString(fvgList[idx].id), fvgList[idx].tLeft, fvgList[idx].top, time[i], fvgList[idx].bot, C_MIT_BG, C_MIT_BG, STYLE_SOLID, 1, "Mitigated FVG");
                  RemoveFvgAt(fvgList, idx);
                 }
              }
            else if(InpFvgDynamicShrink)
              {
               if(fvgList[idx].isBull && low[i] < fvgList[idx].top)
                 {
                  fvgList[idx].top = MathMax(fvgList[idx].bot, low[i]);
                  if((fvgList[idx].top - fvgList[idx].bot) < atr * 0.15)
                     RemoveFvgAt(fvgList, idx);
                 }
               else if(!fvgList[idx].isBull && high[i] > fvgList[idx].bot)
                 {
                  fvgList[idx].bot = MathMin(fvgList[idx].top, high[i]);
                  if((fvgList[idx].top - fvgList[idx].bot) < atr * 0.15)
                     RemoveFvgAt(fvgList, idx);
                 }
              }
           }
         else if(fvgList[idx].state == 1)
           {
            if((fvgList[idx].isBull && close[i] < fvgList[idx].bot) || (!fvgList[idx].isBull && close[i] > fvgList[idx].top))
              {
               if(!InpHideMitigated)
                  CreateRect(g_prefix + "MIFVG_" + IntegerToString(fvgList[idx].id), fvgList[idx].tLeft, fvgList[idx].top, time[i], fvgList[idx].bot, C_MIT_BG, C_MIT_BG, STYLE_DOT, 1, "Mitigated iFVG");
               RemoveFvgAt(fvgList, idx);
              }
           }
        }

      if((InpShowFVG || InpShowIFVG) && i >= 2)
        {
         double bullGap = low[i] - high[i - 2];
         double bearGap = low[i - 2] - high[i];
         if(bullGap > 0.0 && bullGap >= atr * InpMinFVG_ATR && !HasFvgOverlap(fvgList, low[i], high[i - 2], true))
           {
            int sz = ArraySize(fvgList); ArrayResize(fvgList, sz + 1);
            fvgList[sz].id = nextZoneId++; fvgList[sz].tLeft = time[i - 2];
            fvgList[sz].top = low[i]; fvgList[sz].bot = high[i - 2];
            fvgList[sz].origTop = low[i]; fvgList[sz].origBot = high[i - 2];
            fvgList[sz].isBull = true; fvgList[sz].state = 0;
           }
         else if(bearGap > 0.0 && bearGap >= atr * InpMinFVG_ATR && !HasFvgOverlap(fvgList, low[i - 2], high[i], false))
           {
            int sz = ArraySize(fvgList); ArrayResize(fvgList, sz + 1);
            fvgList[sz].id = nextZoneId++; fvgList[sz].tLeft = time[i - 2];
            fvgList[sz].top = low[i - 2]; fvgList[sz].bot = high[i];
            fvgList[sz].origTop = low[i - 2]; fvgList[sz].origBot = high[i];
            fvgList[sz].isBull = false; fvgList[sz].state = 0;
           }
        }

      while(ArraySize(fvgList) > InpMaxActiveFVG)
         RemoveFvgAt(fvgList, 0);

      // 7. Order Block Mitigasyon
      for(int idx = ArraySize(obList) - 1; idx >= 0; idx--)
        {
         if((obList[idx].isBull && close[i] < obList[idx].bot) || (!obList[idx].isBull && close[i] > obList[idx].top))
           {
            if(!InpHideMitigated)
               CreateRect(g_prefix + "MOB_" + IntegerToString(obList[idx].id), obList[idx].tLeft, obList[idx].top, time[i], obList[idx].bot, C_MIT_BG, C_MIT_BG, STYLE_SOLID, 1, "Mitigated OB");
            RemoveObAt(obList, idx);
           }
        }

      while(ArraySize(obList) > InpMaxActiveOB)
         RemoveObAt(obList, 0);

      // 8. AMD / Power of 3 (A -> M -> D)
      if(sessActive[0] && !prevAsiaActive)
        {
         amdPhase       = 1;
         amdBias        = 0;
         amdManipMarked = false;
         amdDistMarked  = false;
         amdTargetPx    = 0.0;
         amdDistTime    = 0;
        }
      if(!sessActive[0] && prevAsiaActive && InpShowAMD && time[i] >= minKzDrawTime && kz[0].hi > 0.0)
         CreateChartText(g_prefix + "AMD_A_" + IntegerToString(kz[0].uid), kz[0].hiTime, kz[0].hi, "A", clrCornflowerBlue, 7, ANCHOR_LOWER);

      if(!sessActive[0] && kz[0].hi > 0.0 && kz[0].lo > 0.0)
        {
         if(amdPhase == 1 && !amdManipMarked)
           {
            bool hitLow  = (low[i] < kz[0].lo);
            bool hitHigh = (high[i] > kz[0].hi);
            if(hitLow && hitHigh)
              {
               amdPhase = 2; amdManipMarked = true;
               amdBias  = (close[i] > open[i]) ? 1 : -1;
               if(InpShowAMD && time[i] >= minKzDrawTime)
                 {
                  if(amdBias == 1) CreateChartText(g_prefix + "AMD_M_" + IntegerToString(i), time[i], low[i] - atr * 0.15, "M v", clrOrange, 7, ANCHOR_UPPER);
                  else             CreateChartText(g_prefix + "AMD_M_" + IntegerToString(i), time[i], high[i] + atr * 0.15, "M ^", clrOrange, 7, ANCHOR_LOWER);
                 }
               if(i == lastClosedBar) liveBarAlertMsg = "AMD Manipulasyon (Judas)";
              }
            else if(hitLow)
              {
               amdPhase = 2; amdBias = 1; amdManipMarked = true;
               if(InpShowAMD && time[i] >= minKzDrawTime)
                  CreateChartText(g_prefix + "AMD_M_" + IntegerToString(i), time[i], low[i] - atr * 0.15, "M v", clrOrange, 7, ANCHOR_UPPER);
               if(i == lastClosedBar) liveBarAlertMsg = "AMD Manipulasyon (Judas Low)";
              }
            else if(hitHigh)
              {
               amdPhase = 2; amdBias = -1; amdManipMarked = true;
               if(InpShowAMD && time[i] >= minKzDrawTime)
                  CreateChartText(g_prefix + "AMD_M_" + IntegerToString(i), time[i], high[i] + atr * 0.15, "M ^", clrOrange, 7, ANCHOR_LOWER);
               if(i == lastClosedBar) liveBarAlertMsg = "AMD Manipulasyon (Judas High)";
              }
           }

         if(amdPhase == 2 && !amdDistMarked)
           {
            double asiaMid = (kz[0].hi + kz[0].lo) * 0.5;
            double asiaRng = kz[0].hi - kz[0].lo;
            if(amdBias == 1 && (close[i] > asiaMid || (intTrend == 1 && close[i] > kz[0].lo && close[i] > open[i]) || bullIFVGThisBar))
              {
               amdPhase      = 3;
               amdDistMarked = true;
               amdDistTime   = time[i];
               amdTargetPx   = (close[i] < kz[0].hi) ? kz[0].hi : (kz[0].hi + asiaRng * 0.5);
               if(InpShowAMD && time[i] >= minKzDrawTime)
                  CreateChartText(g_prefix + "AMD_D_" + IntegerToString(i), time[i], low[i] - atr * 0.25, "> D", clrLime, 8, ANCHOR_UPPER);
               if(i == lastClosedBar) liveBarAlertMsg = "AMD Dagitim Onayi (Long)";
              }
            else if(amdBias == -1 && (close[i] < asiaMid || (intTrend == -1 && close[i] < kz[0].hi && close[i] < open[i]) || bearIFVGThisBar))
              {
               amdPhase      = 3;
               amdDistMarked = true;
               amdDistTime   = time[i];
               amdTargetPx   = (close[i] > kz[0].lo) ? kz[0].lo : (kz[0].lo - asiaRng * 0.5);
               if(InpShowAMD && time[i] >= minKzDrawTime)
                  CreateChartText(g_prefix + "AMD_D_" + IntegerToString(i), time[i], high[i] + atr * 0.25, "> D", clrTomato, 8, ANCHOR_LOWER);
               if(i == lastClosedBar) liveBarAlertMsg = "AMD Dagitim Onayi (Short)";
              }
           }
        }
      prevAsiaActive = sessActive[0];
     }

   // Aktif/Güncel Killzone Kutuları & Uzayan High/Low Çizgileri
   datetime lastBarT = time[rates_total - 1];
   for(int k = 0; k < 4; k++)
     {
      if(kz[k].inBox && InpShowKillzones)
         CreateRect(g_prefix + "KZ_" + kz[k].tag + "_CUR", kz[k].boxT1, MathMax(kz[k].hi, high[rates_total - 1]),
                    lastBarT, MathMin(kz[k].lo, low[rates_total - 1]), kz[k].fillCol, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " (Aktif)");

      if(InpShowSessionLines && kz[k].uid > 0)
        {
         if(kz[k].hi > 0.0 && !kz[k].hiSwept)
           {
            CreateTrendLine(g_prefix + kz[k].tag + "_ACT_H", kz[k].hiTime, kz[k].hi, futureEnd, kz[k].hi, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " High");
            CreateChartText(g_prefix + kz[k].tag + "_ACT_HT", futureEnd, kz[k].hi, kz[k].tag + " High", kz[k].col, 7, ANCHOR_LEFT);
           }
         if(kz[k].lo > 0.0 && !kz[k].loSwept)
           {
            CreateTrendLine(g_prefix + kz[k].tag + "_ACT_L", kz[k].loTime, kz[k].lo, futureEnd, kz[k].lo, kz[k].col, STYLE_SOLID, 1, kz[k].tag + " Low");
            CreateChartText(g_prefix + kz[k].tag + "_ACT_LT", futureEnd, kz[k].lo, kz[k].tag + " Low", kz[k].col, 7, ANCHOR_LEFT);
           }
        }
     }

   // HTF Likidite Pivotları (PD / PW / PM)
   double pdh = iHigh(_Symbol, PERIOD_D1, 1), pdl = iLow(_Symbol, PERIOD_D1, 1);
   double pwh = iHigh(_Symbol, PERIOD_W1, 1), pwl = iLow(_Symbol, PERIOD_W1, 1);
   double pmh = iHigh(_Symbol, PERIOD_MN1, 1), pml = iLow(_Symbol, PERIOD_MN1, 1);

   if(InpShowPD && pdh > 0.0 && pdl > 0.0)
      DrawHTFSet("PD", iTime(_Symbol, PERIOD_D1, 0), futureEnd, pdh, pdl, clrCornflowerBlue, InpShowMid);
   if(InpShowPW && pwh > 0.0 && pwl > 0.0)
      DrawHTFSet("PW", iTime(_Symbol, PERIOD_W1, 0), futureEnd, pwh, pwl, clrMediumSeaGreen, InpShowMid);
   if(InpShowPM && pmh > 0.0 && pml > 0.0)
      DrawHTFSet("PM", iTime(_Symbol, PERIOD_MN1, 0), futureEnd, pmh, pml, clrTomato, InpShowMid);

   // Aktif FVG / iFVG ve OB Kutuları (Kademeli Sağ Uzantı — Çakışma Olmaz)
   datetime fvgEnd = time[rates_total - 1] + (datetime)(g_barSec * 5);
   datetime obEnd  = time[rates_total - 1] + (datetime)(g_barSec * 11);

   int fvgSz = ArraySize(fvgList);
   for(int idx = 0; idx < fvgSz; idx++)
     {
      FvgZone z = fvgList[idx];
      double midP = (z.top + z.bot) * 0.5;
      if(z.state == 0 && InpShowFVG)
        {
         color fc = z.isBull ? C_BULL_FVG_BG : C_BEAR_FVG_BG;
         color bc = z.isBull ? clrMediumSeaGreen : clrTomato;
         CreateRect(g_prefix + "FVG_" + IntegerToString(z.id), z.tLeft, z.top, fvgEnd, z.bot, fc, bc, STYLE_SOLID, 1, "FVG");
         if(InpShowFvgCE)
            CreateTrendLine(g_prefix + "FVGCE_" + IntegerToString(z.id), z.tLeft, midP, fvgEnd, midP, bc, STYLE_DOT, 1, "FVG %50 CE");
         CreateChartText(g_prefix + "FVGT_" + IntegerToString(z.id), fvgEnd, z.top, "FVG", bc, 7, ANCHOR_RIGHT_UPPER);
        }
      else if(z.state == 1 && InpShowIFVG)
        {
         color fc = z.isBull ? C_BULL_IFVG_BG : C_BEAR_IFVG_BG;
         color bc = z.isBull ? clrAqua : clrOrange;
         string lb = z.isBull ? "Bull iFVG" : "Bear iFVG";
         CreateRect(g_prefix + "IFVG_" + IntegerToString(z.id), z.tLeft, z.top, fvgEnd, z.bot, fc, bc, STYLE_DASH, 1, lb);
         if(InpShowFvgCE)
            CreateTrendLine(g_prefix + "IFVGCE_" + IntegerToString(z.id), z.tLeft, midP, fvgEnd, midP, bc, STYLE_DOT, 1, "iFVG %50 CE");
         CreateChartText(g_prefix + "IFVGT_" + IntegerToString(z.id), fvgEnd, z.bot, lb, bc, 7, ANCHOR_RIGHT_LOWER);
        }
     }

   // Aktif Order Block Kutuları
   int obSz = ArraySize(obList);
   if(InpShowOB)
     {
      for(int idx = 0; idx < obSz; idx++)
        {
         ObZone ob = obList[idx];
         color fc = ob.isBull ? C_BULL_OB_BG : C_BEAR_OB_BG;
         color bc = ob.isBull ? clrDodgerBlue : clrOrchid;
         string lb = ob.isBull ? "Bull OB" : "Bear OB";
         CreateRect(g_prefix + "OB_" + IntegerToString(ob.id), ob.tLeft, ob.top, obEnd, ob.bot, fc, bc, STYLE_SOLID, 1, lb);
         CreateChartText(g_prefix + "OBT_" + IntegerToString(ob.id), obEnd, (ob.top + ob.bot) * 0.5, lb, bc, 7, ANCHOR_RIGHT);
        }
     }

   // Aktif Gün Açılış Fiyatları & Dikey Zaman Çizgileri
   if(InpShowOpenPrices || InpShowTimestamps)
     {
      datetime curDayT = iTime(_Symbol, PERIOD_D1, 0);
      datetime open1T = 0, open2T = 0;
      double   open1Px = 0.0, open2Px = 0.0;
      for(int i = startBar; i <= rates_total - 1; i++)
        {
         if(time[i] < curDayT)
            continue;
         MqlDateTime dtO;
         TimeToStruct(time[i], dtO);
         if(open1T == 0 && dtO.hour >= InpOpen1Hour)
           { open1T = time[i]; open1Px = open[i]; }
         if(open2T == 0 && (dtO.hour > InpOpen2Hour || (dtO.hour == InpOpen2Hour && dtO.min >= InpOpen2Min)))
           { open2T = time[i]; open2Px = open[i]; }
        }
      if(InpShowOpenPrices)
        {
         if(open1T > 0)
           {
            CreateTrendLine(g_prefix + "OPEN1", open1T, open1Px, futureEnd, open1Px, clrDarkGray, STYLE_DASH, 1, "Midnight Open");
            CreateChartText(g_prefix + "OPEN1T", futureEnd, open1Px, "Midnight", clrSilver, 7, ANCHOR_LEFT);
           }
         if(open2T > 0)
           {
            CreateTrendLine(g_prefix + "OPEN2", open2T, open2Px, futureEnd, open2Px, clrCornflowerBlue, STYLE_DASH, 1, "NY Open");
            CreateChartText(g_prefix + "OPEN2T", futureEnd, open2Px, "NY Open", clrCornflowerBlue, 7, ANCHOR_LEFT);
           }
        }
      if(InpShowTimestamps)
        {
         if(open1T > 0) CreateVLine(g_prefix + "TS1", open1T, C'55,60,72', "Day / Midnight");
         if(open2T > 0) CreateVLine(g_prefix + "TS2", open2T, C'45,75,58', "NY Open");
        }
     }

   // Aktif Gün AMD Dağıtım Hedef Çizgisi (DOL)
   if(InpShowAmdTarget && amdPhase == 3 && amdTargetPx > 0.0 && amdDistTime > 0)
     {
      color dCol = (amdBias == 1) ? clrLime : clrTomato;
      CreateTrendLine(g_prefix + "AMD_TGT", amdDistTime, amdTargetPx, futureEnd, amdTargetPx, dCol, STYLE_DOT, 1, "D Hedef");
      CreateChartText(g_prefix + "AMD_TGTT", futureEnd, amdTargetPx, "D Hedef", dCol, 7, ANCHOR_LEFT);
     }

   // Sağ Üst ICT Özet Tablosu
   if(InpShowPanel)
     {
      double pdRng = (pdh > 0.0 && pdl > 0.0) ? (pdh - pdl) : 0.0;
      double pwRng = (pwh > 0.0 && pwl > 0.0) ? (pwh - pwl) : 0.0;
      double pmRng = (pmh > 0.0 && pml > 0.0) ? (pmh - pml) : 0.0;
      DrawHudPanel(kz, pdRng, pwRng, pmRng, swgTrend, intTrend, fvgSz, obSz, amdPhase, amdBias, amdTargetPx);
     }

   if(InpEnableAlerts && isNewLiveBar && liveBarAlertMsg != "")
      Alert("[ICT SMC Pro V3] ", _Symbol, " ", EnumToString(_Period), " -> ", liveBarAlertMsg);

   ChartRedraw(0);
   return rates_total;
  }
//+------------------------------------------------------------------+
