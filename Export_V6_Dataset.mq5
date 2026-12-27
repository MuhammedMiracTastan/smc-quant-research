//+------------------------------------------------------------------+
//|                                           Export_V6_Dataset.mq5  |
//|   Multi-Asset Chunked M5 + HTF Dataset + Broker Specs Exporter   |
//|   Tarih / Saat: 2026-11-27 17:40 (+03:00)                        |
//+------------------------------------------------------------------+
#property copyright "Quant SMC Engine"
#property version   "2.10"
#property script_show_inputs

input string   InpSymbols         = "EURUSD,XAUUSD,GBPUSD"; // Ana Semboller (virgulle ayrilmis)
input bool     InpAutoDetectExtra = true;                   // Nasdaq (USTEC/US100/NAS100) ve BTCUSD otomatik tara
input datetime InpDateFrom        = D'2021.01.01 00:00';    // Baslangic Tarihi
input datetime InpDateTo          = D'2026.12.31 23:59';    // Bitis Tarihi
input bool     InpExportM5        = true;                   // M5 Sniper verisini yil yil aktar
input bool     InpExportHTF       = false;                  // H1/H4/D1 dosyalarini yeniden aktar (false = koru)

//+------------------------------------------------------------------+
bool ContainsIgnoreCase(const string haystack, const string needle)
  {
   string h = haystack;
   string n = needle;
   StringToUpper(h);
   StringToUpper(n);
   return (StringFind(h, n) >= 0);
  }

//+------------------------------------------------------------------+
string FindBrokerSymbol(const string &candidates[], const int count)
  {
   int total = SymbolsTotal(false);

   for(int c = 0; c < count; c++)
     {
      for(int i = 0; i < total; i++)
        {
         string s = SymbolName(i, false);
         if(StringCompare(s, candidates[c], false) == 0)
            return s;
        }
     }

   string bestSym = "";
   int bestLen = 999;
   for(int c = 0; c < count; c++)
     {
      for(int i = 0; i < total; i++)
        {
         string s = SymbolName(i, false);
         if(ContainsIgnoreCase(s, candidates[c]))
           {
            int len = StringLen(s);
            if(len < bestLen)
              {
               bestLen = len;
               bestSym = s;
              }
           }
        }
     }
   return bestSym;
  }

//+------------------------------------------------------------------+
void AppendUniqueSymbol(string &list[], int &cnt, const string sym)
  {
   if(sym == "")
      return;
   for(int i = 0; i < cnt; i++)
     {
      if(list[i] == sym)
         return;
     }
   ArrayResize(list, cnt + 1);
   list[cnt] = sym;
   cnt++;
  }

//+------------------------------------------------------------------+
bool ExportSymbolTF(const string sym,
                    const ENUM_TIMEFRAMES tf,
                    const string tfName,
                    const int digits,
                    string &reportLine)
  {
   MqlRates rates[];
   ArraySetAsSeries(rates, false);

   int copied = 0;
   for(int attempt = 0; attempt < 25; attempt++)
     {
      copied = CopyRates(sym, tf, InpDateFrom, InpDateTo, rates);
      bool synced = (bool)SeriesInfoInteger(sym, tf, SERIES_SYNCHRONIZED);
      if(copied > 100 && synced)
         break;
      Sleep(300);
     }

   if(copied <= 0)
     {
      reportLine = StringFormat("%s %s: VERI YOK (err=%d)", sym, tfName, GetLastError());
      Print(reportLine);
      return false;
     }

   string fileName = StringFormat("v6_data\\%s_%s.csv", sym, tfName);
   int handle = FileOpen(fileName, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(handle == INVALID_HANDLE)
     {
      reportLine = StringFormat("%s %s: DOSYA HATASI (err=%d)", sym, tfName, GetLastError());
      Print(reportLine);
      return false;
     }

   FileWriteString(handle, "time,open,high,low,close,tick_volume,spread\r\n");

   for(int i = 0; i < copied; i++)
     {
      string line = StringFormat(
         "%s,%s,%s,%s,%s,%I64d,%d\r\n",
         TimeToString(rates[i].time, TIME_DATE | TIME_MINUTES),
         DoubleToString(rates[i].open, digits),
         DoubleToString(rates[i].high, digits),
         DoubleToString(rates[i].low, digits),
         DoubleToString(rates[i].close, digits),
         rates[i].tick_volume,
         rates[i].spread
      );
      FileWriteString(handle, line);
     }

   FileClose(handle);

   string firstT = TimeToString(rates[0].time, TIME_DATE | TIME_MINUTES);
   string lastT  = TimeToString(rates[copied - 1].time, TIME_DATE | TIME_MINUTES);
   reportLine = StringFormat("%s %s: %d bar (%s -> %s)", sym, tfName, copied, firstT, lastT);
   Print("Aktarildi | ", reportLine);
   return true;
  }

//+------------------------------------------------------------------+
bool ExportSymbolM5Chunked(const string sym,
                           const int digits,
                           string &reportLine)
  {
   string fileName = StringFormat("v6_data\\%s_M5.csv", sym);
   int handle = FileOpen(fileName, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(handle == INVALID_HANDLE)
     {
      reportLine = StringFormat("%s M5: DOSYA HATASI (err=%d)", sym, GetLastError());
      Print(reportLine);
      return false;
     }

   FileWriteString(handle, "time,open,high,low,close,tick_volume,spread\r\n");

   MqlDateTime dtFrom, dtTo;
   TimeToStruct(InpDateFrom, dtFrom);
   TimeToStruct(InpDateTo, dtTo);

   datetime lastWritten = 0;
   string firstT = "";
   string lastT  = "";
   long totalRows = 0;

   for(int yr = dtFrom.year; yr <= dtTo.year; yr++)
     {
      MqlDateTime y1, y2;
      ZeroMemory(y1);
      ZeroMemory(y2);
      y1.year = yr; y1.mon = 1;  y1.day = 1;  y1.hour = 0;  y1.min = 0;
      y2.year = yr; y2.mon = 12; y2.day = 31; y2.hour = 23; y2.min = 59;

      datetime yrStart = StructToTime(y1);
      datetime yrEnd   = StructToTime(y2);
      if(yrStart < InpDateFrom)
         yrStart = InpDateFrom;
      if(yrEnd > InpDateTo)
         yrEnd = InpDateTo;
      if(yrStart > yrEnd)
         continue;

      MqlRates rates[];
      ArraySetAsSeries(rates, false);
      int copied = 0;

      for(int attempt = 0; attempt < 20; attempt++)
        {
         copied = CopyRates(sym, PERIOD_M5, yrStart, yrEnd, rates);
         bool synced = (bool)SeriesInfoInteger(sym, PERIOD_M5, SERIES_SYNCHRONIZED);
         if(copied > 0 && synced)
            break;
         if(synced && copied <= 0 && attempt >= 3)
            break;
         Sleep(250);
        }

      if(copied <= 0)
         continue;

      for(int i = 0; i < copied; i++)
        {
         if(rates[i].time <= lastWritten)
            continue;
         lastWritten = rates[i].time;
         string tStr = TimeToString(rates[i].time, TIME_DATE | TIME_MINUTES);
         if(firstT == "")
            firstT = tStr;
         lastT = tStr;

         string line = StringFormat(
            "%s,%s,%s,%s,%s,%I64d,%d\r\n",
            tStr,
            DoubleToString(rates[i].open, digits),
            DoubleToString(rates[i].high, digits),
            DoubleToString(rates[i].low, digits),
            DoubleToString(rates[i].close, digits),
            rates[i].tick_volume,
            rates[i].spread
         );
         FileWriteString(handle, line);
         totalRows++;
        }
     }

   FileClose(handle);

   if(totalRows <= 0)
     {
      reportLine = StringFormat("%s M5: VERI YOK", sym);
      Print(reportLine);
      return false;
     }

   reportLine = StringFormat("%s M5: %I64d bar (%s -> %s)", sym, totalRows, firstT, lastT);
   Print("Aktarildi | ", reportLine);
   return true;
  }

//+------------------------------------------------------------------+
void OnStart()
  {
   string rawParts[];
   int n = StringSplit(InpSymbols, ',', rawParts);

   string symList[];
   int symCount = 0;

   for(int i = 0; i < n; i++)
     {
      string sym = rawParts[i];
      StringTrimLeft(sym);
      StringTrimRight(sym);
      if(sym != "")
         AppendUniqueSymbol(symList, symCount, sym);
     }

   if(InpAutoDetectExtra)
     {
      string nqCandidates[] = {"USTEC", "US100", "NAS100", "NDX", "NQ100", "NASDAQ"};
      string nqSym = FindBrokerSymbol(nqCandidates, ArraySize(nqCandidates));
      if(nqSym != "")
         AppendUniqueSymbol(symList, symCount, nqSym);

      string btcCandidates[] = {"BTCUSD", "BTCUSDT", "BITCOIN"};
      string btcSym = FindBrokerSymbol(btcCandidates, ArraySize(btcCandidates));
      if(btcSym != "")
         AppendUniqueSymbol(symList, symCount, btcSym);
     }

   if(symCount <= 0)
     {
      Alert("Export_V6_Dataset: Gecerli sembol bulunamadi.");
      return;
     }

   int specHandle = FileOpen("v6_data\\symbol_specs.csv", FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(specHandle != INVALID_HANDLE)
      FileWriteString(specHandle, "symbol,digits,point,tick_size,tick_value,contract_size,usd_per_unit,vol_min,vol_step\r\n");

   string summary = "";
   int okCount = 0;
   int failCount = 0;

   for(int i = 0; i < symCount; i++)
     {
      string sym = symList[i];
      if(!SymbolSelect(sym, true))
        {
         string msg = StringFormat("%s: Market Watch eklenemedi (err=%d)", sym, GetLastError());
         Print(msg);
         summary += msg + "\n";
         failCount++;
         continue;
        }

      int digits     = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
      if(digits <= 0)
         digits = 5;
      double pt      = SymbolInfoDouble(sym, SYMBOL_POINT);
      double tSize   = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tVal    = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      double cSize   = SymbolInfoDouble(sym, SYMBOL_TRADE_CONTRACT_SIZE);
      double vMin    = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
      double vStep   = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
      double usdUnit = (tSize > 0.0 && tVal > 0.0) ? (tVal / tSize) : cSize;

      if(specHandle != INVALID_HANDLE)
        {
         string sLine = StringFormat(
            "%s,%d,%.8f,%.8f,%.6f,%.4f,%.4f,%.4f,%.4f\r\n",
            sym, digits, pt, tSize, tVal, cSize, usdUnit, vMin, vStep
         );
         FileWriteString(specHandle, sLine);
        }

      if(InpExportHTF)
        {
         string lineH1 = "", lineH4 = "", lineD1 = "";
         if(ExportSymbolTF(sym, PERIOD_H1, "H1", digits, lineH1)) okCount++; else failCount++;
         if(ExportSymbolTF(sym, PERIOD_H4, "H4", digits, lineH4)) okCount++; else failCount++;
         if(ExportSymbolTF(sym, PERIOD_D1, "D1", digits, lineD1)) okCount++; else failCount++;
         summary += lineH1 + "\n" + lineH4 + "\n" + lineD1 + "\n";
        }

      if(InpExportM5)
        {
         string lineM5 = "";
         if(ExportSymbolM5Chunked(sym, digits, lineM5))
            okCount++;
         else
            failCount++;
         summary += lineM5 + "\n";
        }
     }

   if(specHandle != INVALID_HANDLE)
      FileClose(specHandle);

   string header = StringFormat("V6.3 M5 Dataset Export Tamamlandi (%d basarili, %d hata):\n", okCount, failCount);
   Print(header, summary);
   Alert(header + summary);
  }
//+------------------------------------------------------------------+
