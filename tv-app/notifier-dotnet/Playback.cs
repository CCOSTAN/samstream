using System;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading;
using Tizen;

namespace Notifier
{
    // Playing or paused, read from the video decoder. No app on the TV reports
    // it, but the decoder raises a hardware interrupt that any app can count in
    // /proc/interrupts. The idea and the sdp_dv figures are @Blacksuite's.
    //
    // The line has a different name on different TVs, so the first read (right
    // after install) marks the one this TV has. With neither, the state stays
    // unknown and nothing else runs.
    //   sdp_dv   (QE55Q64D): playing ~50/s, paused ~24/s, no video 0
    //   sdp_ovde (QN800C):   playing ~131/s, paused 0, no video 0. Paused is
    //                        told from no video by sdp_dp_sysi (~84/s vs 0).
    internal sealed class Playback
    {
        private const string Tag = "SAMSTREAM_NOTI";
        private const string Source = "/proc/interrupts";
        private const int PeriodMs = 500;

        // Calibration, in interrupts per second.
        private const long DvPlaying = 38;
        private const long DvPaused = 14;
        private const long OvdePlaying = 10;
        private const long SysiPaused = 40;

        // In order of preference.
        private static readonly string[] Lines = { "sdp_dv", "sdp_ovde" };
        private const string Display = "sdp_dp_sysi";

        private readonly object _lock = new object();
        private string _line = string.Empty;
        private string _state = string.Empty;
        private long _rate;

        public void Start()
        {
            var thread = new Thread(Watch) { IsBackground = true };
            thread.Start();
        }

        // {"line":"sdp_dv","state":"playing","rate":50}; empty strings until
        // known. Every value is one of this file's own constants or a number.
        public string Json()
        {
            lock (_lock)
            {
                return "{\"line\":\"" + _line + "\",\"state\":\"" + _state +
                    "\",\"rate\":" + _rate + "}";
            }
        }

        private void Watch()
        {
            try
            {
                string[] text = File.ReadAllLines(Source);
                string line = Lines.FirstOrDefault(name => Count(text, name) >= 0);
                if (line == null)
                {
                    Log.Error(Tag, "PLAYBACK no known decoder line");
                    return;
                }
                Log.Error(Tag, "PLAYBACK " + line);
                lock (_lock)
                {
                    _line = line;
                }

                // Two samples back, so each rate covers about one second.
                var clock = System.Diagnostics.Stopwatch.StartNew();
                var before = Sample(File.ReadAllLines(Source), line, 0);
                var last = before;
                string seen = string.Empty;
                while (true)
                {
                    Thread.Sleep(PeriodMs);
                    var now = Sample(File.ReadAllLines(Source), line, clock.ElapsedMilliseconds);
                    long span = now.at - before.at;
                    if (span > 0 && last.at > before.at)
                    {
                        long rate = (now.decoder - before.decoder) * 1000 / span;
                        long display = (now.display - before.display) * 1000 / span;
                        string state = Classify(line, rate, display);
                        lock (_lock)
                        {
                            _rate = rate;
                            // Starting and stopping video blips for half a
                            // second: a state counts once it shows twice.
                            if (state == seen)
                            {
                                _state = state;
                            }
                        }
                        seen = state;
                    }
                    before = last;
                    last = now;
                }
            }
            catch (Exception ex)
            {
                Log.Error(Tag, "PLAYBACK_FAIL " + ex.GetType().Name + ": " + ex.Message);
                lock (_lock)
                {
                    _state = string.Empty;
                }
            }
        }

        private static (long decoder, long display, long at) Sample(
            string[] text, string line, long at) =>
            (Count(text, line), Count(text, Display), at);

        private static string Classify(string line, long rate, long display)
        {
            if (line == "sdp_dv")
            {
                return rate >= DvPlaying ? "playing" : rate >= DvPaused ? "paused" : "none";
            }
            return rate >= OvdePlaying ? "playing" : display >= SysiPaused ? "paused" : "none";
        }

        // Interrupts counted so far on every CPU, or -1 if no line has the name.
        private static long Count(string[] text, string name)
        {
            if (text.Length == 0)
            {
                return -1;
            }
            int cpus = Words(text[0]).Count(w => w.StartsWith("CPU", StringComparison.Ordinal));
            // sdp_dv must not match a longer name such as sdp_dvx.
            var match = new Regex(Regex.Escape(name) + "(?![A-Za-z])");
            long total = -1;
            foreach (string row in text.Skip(1).Where(r => match.IsMatch(r)))
            {
                long sum = Words(row).Skip(1).Take(cpus)
                    .Sum(w => long.TryParse(w, out long n) ? n : 0);
                total = Math.Max(total, 0) + sum;
            }
            return total;
        }

        private static string[] Words(string row) =>
            row.Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
    }
}
