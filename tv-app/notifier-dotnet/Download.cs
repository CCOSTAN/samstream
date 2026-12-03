using System;
using System.IO;
using System.Net.Http;
using System.Threading;

namespace Notifier
{
    // Picture downloads for notifications: a size cap and an overall time limit
    // (a slow body must not hold the app), and a look at the first bytes to tell
    // what the picture is and how big. Every method may run on any thread.
    internal static class Download
    {
        public const int MaxBytes = 8 * 1024 * 1024;
        private const int OverallMilliseconds = 8000;

        // The body of `url`, at most MaxBytes. Throws when it is longer, when the
        // server answers with an error, or when it takes more than 8 seconds.
        public static byte[] Bytes(HttpClient http, string url, CancellationToken token)
        {
            using (var limit = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                limit.CancelAfter(OverallMilliseconds);
                using (var response = http.GetAsync(
                    url, HttpCompletionOption.ResponseHeadersRead, limit.Token)
                    .GetAwaiter().GetResult())
                // Closing the response unblocks a read that has stalled.
                using (limit.Token.Register(response.Dispose))
                {
                    response.EnsureSuccessStatusCode();
                    long? length = response.Content.Headers.ContentLength;
                    if (length.HasValue && length.Value > MaxBytes)
                    {
                        throw new InvalidDataException("picture larger than 8 MB");
                    }
                    using (var body = response.Content.ReadAsStreamAsync().GetAwaiter().GetResult())
                    using (var buffer = new MemoryStream())
                    {
                        var chunk = new byte[16384];
                        int got;
                        while ((got = body.Read(chunk, 0, chunk.Length)) > 0)
                        {
                            buffer.Write(chunk, 0, got);
                            if (buffer.Length > MaxBytes)
                            {
                                throw new InvalidDataException("picture larger than 8 MB");
                            }
                        }
                        return buffer.ToArray();
                    }
                }
            }
        }

        // "jpg" or "png" from the first bytes, null for anything else.
        public static string Extension(byte[] data)
        {
            if (data == null || data.Length < 12)
            {
                return null;
            }
            if (data[0] == 0xFF && data[1] == 0xD8 && data[2] == 0xFF)
            {
                return "jpg";
            }
            return IsPng(data) ? "png" : null;
        }

        // Width and height from the file header, without decoding the picture.
        public static bool TrySize(byte[] data, out int width, out int height)
        {
            width = 0;
            height = 0;
            if (data == null)
            {
                return false;
            }
            if (IsPng(data) && data.Length >= 24)
            {
                width = (data[16] << 24) | (data[17] << 16) | (data[18] << 8) | data[19];
                height = (data[20] << 24) | (data[21] << 16) | (data[22] << 8) | data[23];
                return width > 0 && height > 0;
            }
            if (data.Length < 4 || data[0] != 0xFF || data[1] != 0xD8)
            {
                return false;
            }
            int i = 2;
            while (i + 9 < data.Length)
            {
                if (data[i] != 0xFF)
                {
                    i++;
                    continue;
                }
                int marker = data[i + 1];
                if (marker == 0xFF)
                {
                    i++;
                    continue;
                }
                // Markers without a length: SOI, TEM and the restart markers.
                if (marker == 0xD8 || marker == 0x01 || (marker >= 0xD0 && marker <= 0xD7))
                {
                    i += 2;
                    continue;
                }
                int length = (data[i + 2] << 8) | data[i + 3];
                // Start of frame (not DHT, JPG or DAC): height, then width.
                if (marker >= 0xC0 && marker <= 0xCF &&
                    marker != 0xC4 && marker != 0xC8 && marker != 0xCC)
                {
                    height = (data[i + 5] << 8) | data[i + 6];
                    width = (data[i + 7] << 8) | data[i + 8];
                    return width > 0 && height > 0;
                }
                i += 2 + length;
            }
            return false;
        }

        private static bool IsPng(byte[] data) =>
            data.Length >= 8 && data[0] == 0x89 && data[1] == 0x50 && data[2] == 0x4E &&
            data[3] == 0x47 && data[4] == 0x0D && data[5] == 0x0A && data[6] == 0x1A &&
            data[7] == 0x0A;
    }
}
