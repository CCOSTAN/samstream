using System;
using System.IO;
using System.Threading;
using Tizen;
using Tizen.Multimedia;

namespace Notifier
{
    // The TV's own notification sound, read from the TV when it is needed (it is
    // not shipped with Samstream). Best effort: no file, no sound, no error.
    internal static class Chime
    {
        private const string Tag = "SAMSTREAM_NOTI";
        private const string File = "/usr/share/feedback/sound/operation/normal_noti.wav";

        public static void Play()
        {
            new Thread(() =>
            {
                try
                {
                    if (System.IO.File.Exists(File))
                    {
                        WavPlayer.StartAsync(File, new AudioStreamPolicy(AudioStreamType.System))
                            .GetAwaiter().GetResult();
                    }
                }
                catch (Exception ex)
                {
                    Log.Error(Tag, "CHIME_FAIL " + ex.GetType().Name + ": " + ex.Message);
                }
            }) { IsBackground = true }.Start();
        }
    }
}
