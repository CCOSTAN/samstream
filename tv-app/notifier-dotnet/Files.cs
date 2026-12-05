using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Tizen;
using Tizen.Applications;

namespace Notifier
{
    // Every file the notifier writes (icon copies, downloaded pictures, stills)
    // is called noti-<start>-<n>-<kind>.<ext> in the app's data folder, so cleaning
    // up can only ever touch our own files. They are wiped when the notifier starts, and
    // after each post the old ones go: anything older than a few minutes, all but
    // the newest few, and the oldest ones while the folder is over its byte cap.
    // A file an overlay is still showing is held and never deleted.
    // Every method may run on any thread.
    internal static class Files
    {
        private const string Tag = "SAMSTREAM_NOTI";
        public const string Prefix = "noti-";
        // Camera frames are named by CornerCamera and removed by it; a crash can
        // leave some behind, so the start-up wipe takes them too.
        private const string FramePrefix = "corner-";
        private const int KeepNewest = 12;
        private const long MaxBytes = 32L * 1024 * 1024;
        private static readonly TimeSpan MaxAge = TimeSpan.FromMinutes(5);

        private static readonly object Lock = new object();
        private static readonly HashSet<string> Held = new HashSet<string>();
        private static int _counter;
        // Part of every name, different on each start of the app. The counter
        // alone begins again at 1 after a restart, and the TV may keep an icon by
        // its path: a new file that reused an old path could then show the old
        // picture (or the default bell).
        private static readonly string Start =
            DateTimeOffset.UtcNow.ToUnixTimeSeconds().ToString("x");

        private static string _folder;

        // The folder our files go in. The data folder the TV names for the app is
        // not always there (a 2019 Q80 had none, so every file write failed with
        // "could not find a part of the path"): make it, or fall back to the cache
        // folder, then the temporary one. The first one that works is kept.
        internal static string Dir
        {
            get
            {
                string known = _folder;
                if (known != null)
                {
                    return known;
                }
                var info = Application.Current?.DirectoryInfo;
                foreach (string candidate in new[] { info?.Data, info?.Cache, Path.GetTempPath() })
                {
                    if (string.IsNullOrEmpty(candidate))
                    {
                        continue;
                    }
                    try
                    {
                        Directory.CreateDirectory(candidate);
                        if (Directory.Exists(candidate))
                        {
                            if (candidate != info?.Data)
                            {
                                Log.Info(Tag, "FILES_FOLDER using " + candidate);
                            }
                            _folder = candidate;
                            return candidate;
                        }
                    }
                    catch (Exception ex)
                    {
                        Log.Error(Tag, "FILES_FOLDER " + candidate + " " + ex.GetType().Name + ": " + ex.Message);
                    }
                }
                return null;
            }
        }

        // A new, unused path for a file of this kind ("icon", "image", "still").
        public static string NewPath(string kind, string extension)
        {
            string dir = Dir;
            if (string.IsNullOrEmpty(dir))
            {
                return null;
            }
            return Path.Combine(
                dir, Prefix + Start + "-" + Interlocked.Increment(ref _counter) + "-" + kind + "." +
                    extension);
        }

        // The file must stay until Release (an overlay is showing it).
        public static void Hold(string path)
        {
            if (path != null)
            {
                lock (Lock)
                {
                    Held.Add(path);
                }
            }
        }

        public static void Release(string path)
        {
            if (path != null)
            {
                lock (Lock)
                {
                    Held.Remove(path);
                }
            }
        }

        // At start: nothing from an earlier run or an older version is wanted.
        public static void Wipe()
        {
            string dir = Dir;
            if (string.IsNullOrEmpty(dir))
            {
                return;
            }
            try
            {
                foreach (string path in Directory.GetFiles(dir))
                {
                    string name = Path.GetFileName(path);
                    if (name.StartsWith(Prefix, StringComparison.Ordinal) ||
                        name.StartsWith(FramePrefix, StringComparison.Ordinal) ||
                        name.StartsWith("still-", StringComparison.Ordinal))
                    {
                        TryDelete(path);
                    }
                }
            }
            catch (Exception ex)
            {
                Log.Error(Tag, "WIPE_FAIL " + ex.GetType().Name + ": " + ex.Message);
            }
        }

        // After each post: keep the folder small.
        public static void Trim()
        {
            string dir = Dir;
            if (string.IsNullOrEmpty(dir))
            {
                return;
            }
            try
            {
                var now = DateTime.UtcNow;
                List<FileInfo> files;
                lock (Lock)
                {
                    files = new System.IO.DirectoryInfo(dir).GetFiles(Prefix + "*")
                        .Where(f => !Held.Contains(f.FullName))
                        .OrderByDescending(f => f.LastWriteTimeUtc)
                        .ToList();
                }
                long total = 0;
                int kept = 0;
                foreach (var file in files)
                {
                    bool old = now - file.LastWriteTimeUtc > MaxAge;
                    total += file.Length;
                    if (old || kept >= KeepNewest || total > MaxBytes)
                    {
                        total -= file.Length;
                        TryDelete(file.FullName);
                    }
                    else
                    {
                        kept++;
                    }
                }
            }
            catch (Exception ex)
            {
                Log.Error(Tag, "TRIM_FAIL " + ex.GetType().Name + ": " + ex.Message);
            }
        }

        // How many of our files are there and how big are they (for /health).
        public static string Summary()
        {
            string dir = Dir;
            if (string.IsNullOrEmpty(dir))
            {
                return "files=0 bytes=0";
            }
            try
            {
                var all = new System.IO.DirectoryInfo(dir).GetFiles();
                var mine = all.Where(f => f.Name.StartsWith(Prefix, StringComparison.Ordinal)).ToList();
                return "files=" + mine.Count + " bytes=" + mine.Sum(f => f.Length) +
                    " dir_files=" + all.Length + " dir_bytes=" + all.Sum(f => f.Length);
            }
            catch (Exception)
            {
                return "files=? bytes=?";
            }
        }

        private static void TryDelete(string path)
        {
            try
            {
                File.Delete(path);
            }
            catch (Exception)
            {
                // Still open or already gone: the next trim tries again.
            }
        }
    }
}
