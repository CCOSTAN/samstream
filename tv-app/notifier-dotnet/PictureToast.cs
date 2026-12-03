using System;
using System.Net.Http;
using System.Threading;
using Tizen;
using Tizen.Applications;
using Tizen.NUI;
using Tizen.NUI.BaseComponents;
using Timer = Tizen.NUI.Timer;

namespace Notifier
{
    // A notification with a big picture: a card drawn to look like Samsung's own
    // toast (dark rounded card, a title with a small icon, the message under it),
    // with the picture as a larger media area above the text. Samsung's own
    // toast cannot show more than a small thumbnail, so this is drawn here, in a
    // transparent Notification window like the corner camera's.
    // The picture is fetched first and the card opens only once it is there, so a
    // bad address never shows an empty card: `fail` runs instead (on the main
    // thread) and the caller posts the plain notification.
    // Every method here runs on the main thread, except the download.
    internal sealed class PictureToast
    {
        private const string Tag = "SAMSTREAM_NOTI";
        private const int Pad = 24;
        private const int Gap = 14;
        private const int IconSize = 40;
        // A label with an ellipsis shows only "..." when its height is less than one
        // line of the font, so these are well above 1.3 times the text size.
        private const int TitleHeight = 48;
        private const int TitlePixels = 28;
        private const int MessagePixels = 22;
        private const int MessageLineHeight = 36;
        // Where Samsung's own toast sits: at the top right, this far from the edges.
        private const int EdgeX = 64;
        private const int EdgeY = 60;
        private const int FadeMilliseconds = 200;
        private const int FadeStep = 25;

        // Colours are made when a card is drawn, never in a static field: NUI's
        // Color wraps a native object that does not exist yet while the app starts.
        private static Color TitleColour() => new Color(0.93f, 0.95f, 0.98f, 1.0f);
        private static Color MessageColour() => new Color(0.72f, 0.77f, 0.83f, 1.0f);
        private static Color MediaColour() => new Color(0.03f, 0.05f, 0.09f, 1.0f);

        private static readonly HttpClient Http = new HttpClient
        {
            Timeout = Timeout.InfiniteTimeSpan, // Download enforces its own limit
        };

        private Window _window;
        private View _card;
        private string _picture;
        private string _iconCopy;
        private CancellationTokenSource _stop;
        // Timers stay referenced or they are collected and stop ticking.
        private Timer _close;
        private Timer _fade;
        private Timer _place;
        private int _run;
        private float _opacity;
        private TextLabel _title;
        private TextLabel _message;

        public static bool KnownCorner(string corner) =>
            corner == "top_left" || corner == "top_right" ||
            corner == "bottom_left" || corner == "bottom_right" || corner == "center";

        public static bool KnownFit(string fit) =>
            fit == "contain" || fit == "cover" || fit == "fill";

        public void Show(
            string corner, string size, int seconds, string url, string title, string message,
            string fit, string icon, bool chime, Action<Action> onMain, Action fail)
        {
            Close();
            _stop = new CancellationTokenSource();
            var token = _stop.Token;
            int run = ++_run;
            new Thread(() =>
            {
                byte[] bytes = null;
                string path = null;
                try
                {
                    bytes = Download.Bytes(Http, url, token);
                    string extension = Download.Extension(bytes);
                    if (extension == null)
                    {
                        throw new InvalidOperationException("not a JPEG or PNG picture");
                    }
                    path = Files.NewPath("still", extension);
                    if (path == null)
                    {
                        throw new InvalidOperationException("no data folder");
                    }
                    Files.Hold(path);
                    System.IO.File.WriteAllBytes(path, bytes);
                }
                catch (Exception ex)
                {
                    if (!token.IsCancellationRequested)
                    {
                        Log.Error(Tag, "IMAGE_FAIL " + ex.GetType().Name + ": " + ex.Message);
                    }
                    Discard(path);
                    path = null;
                }
                if (token.IsCancellationRequested)
                {
                    Discard(path);
                    return;
                }
                int width = 0;
                int height = 0;
                if (path != null)
                {
                    Download.TrySize(bytes, out width, out height);
                }
                onMain(() =>
                {
                    // Something else took the screen in the meantime.
                    if (run != _run || token.IsCancellationRequested)
                    {
                        Discard(path);
                        return;
                    }
                    if (path == null)
                    {
                        fail();
                        return;
                    }
                    try
                    {
                        Open(corner, size, seconds, path, width, height, title, message, fit, icon);
                        if (chime)
                        {
                            Chime.Play();
                        }
                    }
                    catch (Exception ex)
                    {
                        Log.Error(Tag, "TOAST_FAIL " + ex.GetType().Name + ": " + ex.Message);
                        Close();
                        fail();
                    }
                });
            }) { IsBackground = true }.Start();
        }

        private void Open(
            string corner, string size, int seconds, string path, int pictureWidth,
            int pictureHeight, string title, string message, string fit, string icon)
        {
            _picture = path;
            Size2D media = CornerCamera.Sizes[size];
            bool hasTitle = !string.IsNullOrEmpty(title);
            bool hasMessage = !string.IsNullOrEmpty(message);
            int width = media.Width + 2 * Pad;
            int innerWidth = width - 2 * Pad;
            // Longer than a line of this width: two lines, then an ellipsis.
            int lines = hasMessage && message.Length * 12 > innerWidth ? 2 : 1;
            int textHeight = (hasTitle ? TitleHeight : 0) +
                (hasMessage ? MessageLineHeight * lines : 0);
            int height = Pad + media.Height + (textHeight > 0 ? Gap + textHeight : 0) + Pad;
            int x = corner == "center" ? (CornerCamera.ScreenWidth - width) / 2
                : corner.EndsWith("right") ? CornerCamera.ScreenWidth - EdgeX - width : EdgeX;
            int y = corner == "center" ? (CornerCamera.ScreenHeight - height) / 2
                : corner.StartsWith("bottom") ? CornerCamera.ScreenHeight - EdgeY - height : EdgeY;

            _card = new View { Size2D = new Size2D(width, height) };
            string res = Application.Current.DirectoryInfo.Resource;
            _card.Add(new ImageView
            {
                Size2D = new Size2D(width, height),
                ResourceUrl = System.IO.Path.Combine(res, "frames", "card.9.png"),
            });
            var frame = new View
            {
                Size2D = media,
                Position2D = new Position2D(Pad, Pad),
                BackgroundColor = MediaColour(),
            };
            frame.Add(Picture(path, media, pictureWidth, pictureHeight, fit));
            _card.Add(frame);

            int top = Pad + media.Height + Gap;
            // The text sits in a view of its own, like the corner camera's caption.
            var text = new View
            {
                Size2D = new Size2D(width, height - top),
                Position2D = new Position2D(0, top),
            };
            _card.Add(text);
            top = 0;
            if (hasTitle)
            {
                int side = Pad + IconSize + 12;
                var heading = new TextLabel
                {
                    Text = title,
                    PixelSize = TitlePixels,
                    TextColor = TitleColour(),
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center,
                    Ellipsis = true,
                    Size2D = new Size2D(width - 2 * side, TitleHeight),
                    Position2D = new Position2D(side, top),
                };
                text.Add(heading);
                _title = heading;
                string iconFile = Program.IconCopy(Program.ResolveIcon(icon));
                if (iconFile != null)
                {
                    Files.Hold(iconFile);
                    _iconCopy = iconFile;
                    text.Add(new ImageView
                    {
                        Size2D = new Size2D(IconSize, IconSize),
                        Position2D = new Position2D(width - Pad - IconSize, 0),
                        ResourceUrl = iconFile,
                    });
                }
                top += TitleHeight;
            }
            if (hasMessage)
            {
                _message = new TextLabel
                {
                    Text = message,
                    PixelSize = MessagePixels,
                    TextColor = MessageColour(),
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Top,
                    MultiLine = lines > 1,
                    Ellipsis = true,
                    Size2D = new Size2D(innerWidth, MessageLineHeight * lines),
                    Position2D = new Position2D(Pad, top),
                };
                text.Add(_message);
            }

            var own = CornerCamera.NewWindow(x, y, width, height);
            if (own != null)
            {
                _window = own;
                own.GetDefaultLayer().Add(_card);
                CornerCamera.Try("show", () => own.Show());
                // The compositor can ignore a size set before the window is up:
                // set it again once it is.
                PlaceLater(own, () =>
                {
                    own.WindowSize = new Size2D(width, height);
                    own.WindowPosition = new Position2D(x, y);
                });
            }
            else
            {
                // Older TVs: the app's own window covers the screen while it is up.
                var main = Window.Instance;
                _window = main;
                _card.Position2D = new Position2D(x, y);
                main.GetDefaultLayer().Add(_card);
                CornerCamera.MakeNotification(main);
                CornerCamera.Try("show", () => main.Show());
                CornerCamera.Grow(main);
                PlaceLater(main, () =>
                {
                    CornerCamera.Idle(main);
                    CornerCamera.Grow(main);
                });
            }

            _opacity = 1.0f;
            _close = new Timer((uint)seconds * 1000);
            _close.Tick += (s, e) =>
            {
                FadeOut();
                return false;
            };
            _close.Start();
            Log.Error(Tag, "TOAST_OK " + size + " " + fit + " " + pictureWidth + "x" + pictureHeight);
        }

        // Contain: all of it, with bars. Cover: fills the box, showing the middle
        // of the picture (a pixel area, no clipping needed). Fill: stretched.
        // Without the file's own size: stretched.
        private static ImageView Picture(
            string path, Size2D media, int pictureWidth, int pictureHeight, string fit)
        {
            var view = new ImageView { Size2D = media, ResourceUrl = path };
            if (fit == "fill" || pictureWidth <= 0 || pictureHeight <= 0)
            {
                return view;
            }
            double across = (double)media.Width / pictureWidth;
            double down = (double)media.Height / pictureHeight;
            if (fit == "cover")
            {
                // The part of the picture that has the box's shape, centred.
                float shown = (float)(Math.Min(across, down) / Math.Max(across, down));
                bool wide = across < down; // picture wider than the box
                view.PixelArea = wide
                    ? new Vector4((1 - shown) / 2, 0, shown, 1)
                    : new Vector4(0, (1 - shown) / 2, 1, shown);
                return view;
            }
            double scale = Math.Min(across, down);
            int width = (int)(pictureWidth * scale);
            int height = (int)(pictureHeight * scale);
            view.Size2D = new Size2D(width, height);
            view.Position2D = new Position2D(
                (media.Width - width) / 2, (media.Height - height) / 2);
            return view;
        }

        private void PlaceLater(Window window, Action place)
        {
            _place = new Timer(500);
            _place.Tick += (s, e) =>
            {
                if (_window == window)
                {
                    CornerCamera.Try("place", place);
                }
                return false;
            };
            _place.Start();
        }

        private void FadeOut()
        {
            _fade?.Stop();
            _fade = new Timer(FadeStep);
            _fade.Tick += (s, e) =>
            {
                _opacity = Math.Max(0.0f, _opacity - (float)FadeStep / FadeMilliseconds);
                if (_card != null)
                {
                    _card.Opacity = _opacity;
                }
                if (_opacity > 0.0f)
                {
                    return true;
                }
                Close();
                return false;
            };
            _fade.Start();
        }

        // Take the card down and free everything it held.
        public void Close()
        {
            _stop?.Cancel();
            _stop = null;
            _run++;
            _close?.Stop();
            _fade?.Stop();
            _place?.Stop();
            _title = null;
            _message = null;
            var window = _window;
            _window = null;
            if (_card != null)
            {
                window?.GetDefaultLayer().Remove(_card);
                _card.Dispose();
                _card = null;
            }
            if (window != null && window != Window.Instance)
            {
                CornerCamera.Try("hide", () => window.Hide());
                CornerCamera.Try("dispose", () => window.Dispose());
            }
            if (window != null)
            {
                CornerCamera.StayBehind();
            }
            Discard(_picture);
            Discard(_iconCopy);
            _picture = null;
            _iconCopy = null;
        }

        // Release the hold and delete the file: it is no longer on screen.
        private static void Discard(string path)
        {
            if (path != null)
            {
                Files.Release(path);
                CornerCamera.Delete(path);
            }
        }
    }
}
