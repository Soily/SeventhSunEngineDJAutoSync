using System;
using System.Drawing;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Threading;
using System.Collections.Specialized;
using System.Windows.Automation;
using System.Collections.Generic;

public static class SssAutoDrop {
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint flags);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    // One marker for every input emitted by this process and child workers.
    // The passive Python session observer ignores only injected events with
    // this marker, not remote input or input from unrelated software.
    public const uint AutoSyncInputTag = 0x53534153u;
    static readonly UIntPtr InputTag = new UIntPtr(AutoSyncInputTag);
    [StructLayout(LayoutKind.Sequential)]
    struct NativeMouse { public int X, Y; public uint Data, Flags, Time; public UIntPtr Extra; }
    [StructLayout(LayoutKind.Sequential)]
    struct NativeKey { public ushort Key, Scan; public uint Flags, Time; public UIntPtr Extra; }
    [StructLayout(LayoutKind.Explicit)]
    struct NativeInputData {
        [FieldOffset(0)] public NativeMouse Mouse;
        [FieldOffset(0)] public NativeKey Key;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct NativeInput { public uint Type; public NativeInputData Data; }
    [DllImport("user32.dll", SetLastError=true)]
    static extern uint SendInput(uint count, NativeInput[] inputs, int size);
    static NativeInput MouseInput(uint flags, int x, int y, uint data) {
        return new NativeInput { Type=0, Data=new NativeInputData {
            Mouse=new NativeMouse { X=x, Y=y, Flags=flags, Data=data, Extra=InputTag } } };
    }
    static NativeInput KeyInput(ushort key, ushort scan, uint flags) {
        return new NativeInput { Type=1, Data=new NativeInputData {
            Key=new NativeKey { Key=key, Scan=scan, Flags=flags, Extra=InputTag } } };
    }
    static void Send(params NativeInput[] inputs) {
        if (inputs.Length==0) return;
        uint count=SendInput((uint)inputs.Length,inputs,Marshal.SizeOf(typeof(NativeInput)));
        if (count!=(uint)inputs.Length)
            throw new InvalidOperationException("Windows could not deliver all AutoSync input events (" + count + "/" + inputs.Length + ", error " + Marshal.GetLastWin32Error() + ").");
    }
    public static int AbsoluteCoordinate(int position, int origin, int extent) {
        long offset=(long)position-origin;
        if (extent<=0 || offset<0 || offset>=extent)
            throw new ArgumentOutOfRangeException("position");
        // Aim at the center of the pixel's 16-bit virtual-desktop interval.
        return (int)Math.Min(65535,(offset*65536L+32768L)/extent);
    }
    static bool MoveCursor(int x, int y) {
        var screen=SystemInformation.VirtualScreen;
        if (!screen.Contains(x,y)) return false;
        var point=new Point(x,y);
        if (Cursor.Position==point) return true;
        Send(MouseInput(0xE001,AbsoluteCoordinate(x,screen.Left,screen.Width),
                        AbsoluteCoordinate(y,screen.Top,screen.Height),0));
        // SendInput queues a physical-coordinate movement; verify the exact
        // actual pixel before using the existing focus/owner/click checks.
        for (int attempt=0;attempt<10;++attempt) {
            if (Cursor.Position==point) return true;
            Thread.Sleep(10);
        }
        return Cursor.Position==point;
    }
    public static void PressKey(int key) {
        ushort k=(ushort)key;
        Send(KeyInput(k,0,0),KeyInput(k,0,2));
        Thread.Sleep(30);
    }
    public static void KeyChord(int modifier, int key) {
        ushort m=(ushort)modifier, k=(ushort)key;
        Send(KeyInput(m,0,0),KeyInput(k,0,0),KeyInput(k,0,2),KeyInput(m,0,2));
        Thread.Sleep(30);
    }
    public static void TypeText(string text) {
        var inputs=new List<NativeInput>();
        foreach (char ch in text) {
            inputs.Add(KeyInput(0,ch,4));
            inputs.Add(KeyInput(0,ch,6));
        }
        Send(inputs.ToArray());
        Thread.Sleep(30);
    }
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    [DllImport("user32.dll")]
    static extern bool ShowWindowAsync(IntPtr h, int cmd);

    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr h);

    [DllImport("user32.dll")]
    static extern bool IsZoomed(IntPtr h);

    [DllImport("user32.dll")]
    static extern bool SetForegroundWindow(IntPtr h);

    [DllImport("user32.dll")]
    static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd, out NativeRect bounds);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint message, IntPtr wParam,
        IntPtr lParam, uint flags, uint timeout, out IntPtr result);
    [StructLayout(LayoutKind.Sequential)]
    struct NativeRect { public int Left, Top, Right, Bottom; }

    static bool IsCaption(IntPtr hwnd, Point p) {
        if (WindowFromPoint(p) != hwnd || !IsWindowEnabled(hwnd) || IsIconic(hwnd))
            return false;
        // WM_NCHITTEST must identify HTCAPTION, never a button or the client area.
        IntPtr hit;
        var coords = new IntPtr((p.X & 0xffff) | (p.Y << 16));
        return SendMessageTimeout(hwnd, 0x84, IntPtr.Zero, coords, 2, 300, out hit) != IntPtr.Zero
            && hit.ToInt64() == 2;
    }

    static bool TryCaptionFocus(IntPtr hwnd) {
        NativeRect rect;
        if (!GetWindowRect(hwnd, out rect)) return false;
        var point = new Point(rect.Left + (rect.Right-rect.Left)/2,
            rect.Top + SystemInformation.FrameBorderSize.Height + SystemInformation.CaptionHeight/2);
        if (!IsCaption(hwnd, point) || CurrentMouseButtons() != MouseButtons.None ||
            CurrentModifiers() != Keys.None || !MoveCursor(point.X, point.Y)) return false;
        Thread.Sleep(100);
        if (Cursor.Position != point || !IsCaption(hwnd, point) ||
            CurrentMouseButtons() != MouseButtons.None || CurrentModifiers() != Keys.None) return false;
        if (GetForegroundWindow() != hwnd) { ClickMouse(false); }
        for (int i=0; i<10 && GetForegroundWindow()!=hwnd; i++) Thread.Sleep(50);
        return GetForegroundWindow()==hwnd;
    }

    // Maximize the actual Engine DJ window, not merely the display mode.
    // Do not move a fullscreen window, and preserve its current monitor.
    public static Rectangle MaximizeEngineWindow(int pid) {
        using (var process = System.Diagnostics.Process.GetProcessById(pid)) {
            process.Refresh();
            IntPtr hwnd = process.MainWindowHandle;
            if (hwnd == IntPtr.Zero)
                throw new InvalidOperationException("Engine DJ main window unavailable.");
            var monitor = Screen.FromHandle(hwnd).Bounds;
            if (!IsIconic(hwnd)) {
                var current = ClientArea(hwnd);
                if (monitor.Contains(current) && (IsZoomed(hwnd) || current.Equals(monitor)))
                    return current;
            }
            ShowWindowAsync(hwnd, 3); // SW_MAXIMIZE; no synthetic mouse input
            for (int attempt=0; attempt<40; ++attempt) {
                Thread.Sleep(50);
                if (IsIconic(hwnd)) continue;
                var current = ClientArea(hwnd);
                if (Screen.FromHandle(hwnd).Bounds.Contains(current) &&
                    (IsZoomed(hwnd) || current.Equals(Screen.FromHandle(hwnd).Bounds)))
                    return current;
            }
            throw new InvalidOperationException("Engine DJ window could not be maximized within its monitor.");
        }
    }

    public static void ActivateEngineWindow(int pid) {
        using (var process = System.Diagnostics.Process.GetProcessById(pid)) {
            process.Refresh();
            IntPtr hwnd = process.MainWindowHandle;

            if (hwnd == IntPtr.Zero)
                throw new InvalidOperationException(
                    "Engine DJ main window unavailable.");

            MaximizeEngineWindow(pid);
            process.Refresh();
            hwnd = process.MainWindowHandle;

            for (int attempt = 0; attempt < 5; attempt++) {
                if (GetForegroundWindow() == hwnd)
                    return;

                SetForegroundWindow(hwnd);
                Thread.Sleep(400);
            }

            if (GetForegroundWindow() == hwnd) return;
            process.Refresh();
            uint owner;
            GetWindowThreadProcessId(hwnd, out owner);
            if (process.MainWindowHandle == hwnd && owner == (uint)pid && TryCaptionFocus(hwnd))
                return;
            uint foreground;
            GetWindowThreadProcessId(GetForegroundWindow(), out foreground);
            throw new InvalidOperationException(String.Format(
                "Engine DJ activation deferred (target PID {0}, foreground PID {1}, enabled {2}, minimized {3}).",
                pid, foreground, IsWindowEnabled(hwnd), IsIconic(hwnd)));
        }
    }

    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr hwnd, out NativeRect bounds);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr hwnd, ref Point point);

    public static void InitializeDpi() {
        // UI Automation returns physical pixels. PowerShell may already have set process DPI.
        try {
            if (SetThreadDpiAwarenessContext(new IntPtr(-4)) != IntPtr.Zero ||
                SetThreadDpiAwarenessContext(new IntPtr(-3)) != IntPtr.Zero) return;
        } catch (EntryPointNotFoundException) { }
        SetProcessDPIAware();
    }

    public static Rectangle ClientArea(IntPtr hwnd) {
        NativeRect rect;
        Point origin = Point.Empty;
        if (!GetClientRect(hwnd, out rect) || !ClientToScreen(hwnd, ref origin) ||
            rect.Right <= 0 || rect.Bottom <= 0 || IsIconic(hwnd))
            throw new InvalidOperationException("Engine DJ client area unavailable.");
        return new Rectangle(origin.X, origin.Y, rect.Right, rect.Bottom);
    }

    public static Point SourcePosition(Rectangle work, Point target, Size size) {
        if (!work.Contains(target) || size.Width > work.Width || size.Height > work.Height)
            throw new InvalidOperationException("Import target outside usable monitor area.");
        return new Point(target.X < work.Left + work.Width/2 ? work.Right-size.Width : work.Left, work.Top);
    }
    public static bool SameNavigationFrame(Bitmap before, Bitmap after) {
        if (before == null || after == null || before.Size != after.Size) return false;
        // Sample actual pixels from the complete viewport using locked bitmap
        // buffers; GetPixel on every coordinate is too slow for long scans.
        System.Drawing.Imaging.BitmapData a=null,b=null;
        var rect=new Rectangle(0,0,before.Width,before.Height);
        try {
            a=before.LockBits(rect,System.Drawing.Imaging.ImageLockMode.ReadOnly,System.Drawing.Imaging.PixelFormat.Format32bppArgb);
            b=after.LockBits(rect,System.Drawing.Imaging.ImageLockMode.ReadOnly,System.Drawing.Imaging.PixelFormat.Format32bppArgb);
            var first=new byte[before.Width*4]; var second=new byte[before.Width*4];
            int changed=0;
            for (int y=0;y<before.Height;y+=2) {
                Marshal.Copy(IntPtr.Add(a.Scan0,y*a.Stride),first,0,first.Length);
                Marshal.Copy(IntPtr.Add(b.Scan0,y*b.Stride),second,0,second.Length);
                for (int x=0;x<first.Length;x+=8) {
                    if (Math.Abs(first[x]-second[x])>8 || Math.Abs(first[x+1]-second[x+1])>8 || Math.Abs(first[x+2]-second[x+2])>8) {
                        if (++changed>2) return false;
                    }
                }
            }
            return true;
        } finally {
            if (a!=null) before.UnlockBits(a);
            if (b!=null) after.UnlockBits(b);
        }
    }
    public static Bitmap CaptureRegion(Rectangle region) {
        var image = new Bitmap(region.Width, region.Height);
        try {
            using (var graphics = Graphics.FromImage(image))
                graphics.CopyFromScreen(region.Location, Point.Empty, region.Size);
            return image;
        } catch { image.Dispose(); throw; }
    }

    // A Qt playlist menu is painted into the Engine DJ surface. Isolate the
    // newly visible panel before OCR, excluding the underlying playlist text.
    public static Rectangle PlaylistPopupBounds(Bitmap before, Bitmap after, Rectangle region, Point anchor) {
        if (before.Size != after.Size || before.Size != region.Size) return Rectangle.Empty;
        const int step=2, minWidth=54;
        var groups = new List<List<Rectangle>>();
        for (int y=0; y<after.Height; y+=step) {
            int start=-1, last=-1;
            var runs = new List<Rectangle>();
            for (int x=0; x<after.Width; x+=step) {
                Color a=after.GetPixel(x,y), b=before.GetPixel(x,y);
                int low=Math.Min(a.R,Math.Min(a.G,a.B)), high=Math.Max(a.R,Math.Max(a.G,a.B));
                int change=Math.Max(Math.Abs(a.R-b.R),Math.Max(Math.Abs(a.G-b.G),Math.Abs(a.B-b.B)));
                if (low<35 || high>145 || high-low>22 || change<12) continue;
                if (last<0 || x-last>24) {
                    if (start>=0 && last-start+step>=minWidth) runs.Add(new Rectangle(start,y,last-start+step,step));
                    start=x;
                }
                last=x;
            }
            if (start>=0 && last-start+step>=minWidth) runs.Add(new Rectangle(start,y,last-start+step,step));
            foreach (var run in runs) {
                List<Rectangle> match=null;
                bool ambiguous=false;
                foreach (var group in groups) {
                    var prev=group[group.Count-1];
                    if (y-prev.Y>12 || y<=prev.Y || Math.Abs(run.Left-prev.Left)>24 || Math.Abs(run.Right-prev.Right)>24) continue;
                    if (match!=null) { ambiguous=true; break; }
                    match=group;
                }
                if (ambiguous) continue;
                if (match==null) { match=new List<Rectangle>(); groups.Add(match); }
                match.Add(run);
            }
        }
        var candidates = new List<Rectangle>();
        foreach (var group in groups) {
            int top=group[0].Top, bottom=group[group.Count-1].Bottom;
            if (bottom-top<60 || group.Count*step<(bottom-top)*0.65) continue;
            var lefts=new List<int>(); var rights=new List<int>();
            foreach (var row in group) { lefts.Add(row.Left); rights.Add(row.Right); }
            lefts.Sort(); rights.Sort();
            int left=lefts[lefts.Count/2], right=rights[rights.Count/2];
            if (right-left<minWidth) continue;
            int ax=anchor.X-region.X, ay=anchor.Y-region.Y;
            if (Math.Min(Math.Abs(ax-left),Math.Abs(ax-right))>24 ||
                Math.Min(Math.Abs(ay-top),Math.Abs(ay-bottom))>24) continue;
            // Include the sampled edges but not unrelated text behind the menu.
            candidates.Add(Rectangle.FromLTRB(region.Left+Math.Max(0,left-2),region.Top+Math.Max(0,top-2),
                region.Left+Math.Min(region.Width,right+2),region.Top+Math.Min(region.Height,bottom+2)));
        }
        return candidates.Count==1 ? candidates[0] : Rectangle.Empty;
    }
    public static bool OwnsPoint(int pid, Point p) { return Owner(p) == (uint)pid; }
    static AutomationElement Anchor(AutomationElement root, string id) {
        var a = root.FindAll(TreeScope.Descendants,new PropertyCondition(AutomationElement.AutomationIdProperty,id));
        if (a.Count != 1 || a[0].Current.IsOffscreen) throw new InvalidOperationException("Missing or ambiguous UI anchor: " + id);
        return a[0];
    }
    public static Rectangle PlaylistRegion(int pid) {
        var process = System.Diagnostics.Process.GetProcessById(pid);
        var root = AutomationElement.FromHandle(process.MainWindowHandle);
        var nav = Anchor(root,"CollectionNavigationBar.AllCollections.Collection.Craylist").Current.BoundingRectangle;
        var filter = Anchor(root,"FilterBoxButton").Current.BoundingRectangle;
        var device = Anchor(root,"DevicePanelButton").Current.BoundingRectangle;
        var region = Rectangle.FromLTRB((int)Math.Ceiling(nav.Right), (int)Math.Ceiling(filter.Bottom), (int)Math.Floor(filter.Right), (int)Math.Floor(device.Top));
        if (region.Width < 60 || region.Height < 30 || !Screen.FromRectangle(region).Bounds.Contains(region)) throw new InvalidOperationException("Playlist region not fully visible");
        return region;
    }
    static uint Owner(Point p) { uint id; GetWindowThreadProcessId(GetAncestor(WindowFromPoint(p), 2), out id); return id; }
    static void Escape() { PressKey(27); }
    // WinForms Control.MouseButtons/ModifierKeys use GetKeyState, which is
    // tied to the calling thread's message queue. Native PowerShell workers
    // need the current desktop state, including after their own SendInput.
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    static bool IsDown(int key) { return (GetAsyncKeyState(key) & 0x8000) != 0; }
    static MouseButtons CurrentMouseButtons() {
        MouseButtons buttons=MouseButtons.None;
        if (IsDown(1)) buttons |= MouseButtons.Left;
        if (IsDown(2)) buttons |= MouseButtons.Right;
        if (IsDown(4)) buttons |= MouseButtons.Middle;
        if (IsDown(5)) buttons |= MouseButtons.XButton1;
        if (IsDown(6)) buttons |= MouseButtons.XButton2;
        return buttons;
    }
    static Keys CurrentModifiers() {
        Keys keys=Keys.None;
        if (IsDown(16)) keys |= Keys.Shift;
        if (IsDown(17)) keys |= Keys.Control;
        if (IsDown(18)) keys |= Keys.Alt;
        return keys;
    }
    static void Mouse(uint flag) { Send(MouseInput(flag,0,0,0)); }
    static void ClickMouse(bool right) {
        if (CurrentMouseButtons()!=MouseButtons.None || CurrentModifiers()!=Keys.None)
            throw new InvalidOperationException("Mouse click cancelled: input already held.");
        // Submit press and release in one batch, not two independently queued
        // calls. Give the input stream time to process the matching release.
        Send(MouseInput(right ? 8u : 2u,0,0,0), MouseInput(right ? 16u : 4u,0,0,0));
        Thread.Sleep(30);
        var deadline=System.Diagnostics.Stopwatch.StartNew();
        while (IsDown(right ? 2 : 1)) {
            if (deadline.ElapsedMilliseconds>=250)
                throw new InvalidOperationException("Mouse click release not observed; input still held.");
            Thread.Sleep(10);
        }
        // Never synthesize a release for unrelated held user input.
        if (CurrentMouseButtons()!=MouseButtons.None || CurrentModifiers()!=Keys.None)
            throw new InvalidOperationException("Mouse click completed but other input is held.");
    }
    static void CheckNavigationPoint(int pid, Point p) {
        uint foregroundPid;
        GetWindowThreadProcessId(GetForegroundWindow(), out foregroundPid);
        if (foregroundPid != (uint)pid || Owner(p) != (uint)pid || CurrentMouseButtons() != MouseButtons.None)
            throw new InvalidOperationException("Playlist navigation requires an unobscured Engine DJ desktop.");
        if (!MoveCursor(p.X,p.Y)) throw new InvalidOperationException("Could not position cursor.");
    }
    [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] static extern IntPtr GetClipboardOwner();
    public static void CheckLibrary(int pid) {
        using (var process = System.Diagnostics.Process.GetProcessById(pid)) {
            var expected=process.MainWindowHandle;
            var actual=GetForegroundWindow();
            uint owner;
            GetWindowThreadProcessId(actual,out owner);
            var modifiers=CurrentModifiers();
            var buttons=CurrentMouseButtons();
            if (expected==IntPtr.Zero || actual!=expected)
                throw new InvalidOperationException(String.Format(
                    "Engine DJ focus changed: expected HWND 0x{0:X} PID {1}; foreground HWND 0x{2:X} PID {3}.",
                    expected.ToInt64(),pid,actual.ToInt64(),owner));
            if (modifiers!=Keys.None || buttons!=MouseButtons.None)
                throw new InvalidOperationException(String.Format(
                    "Engine DJ input held: modifiers {0}; mouse buttons {1}.",modifiers,buttons));
        }
    }
    public static void LibraryClick(int pid, Point point, bool right) {
        CheckLibrary(pid);
        CheckNavigationPoint(pid,point);
        CheckLibrary(pid);
        if (Cursor.Position != point || GetAncestor(WindowFromPoint(point),2) != GetForegroundWindow())
            throw new InvalidOperationException("Library click target changed.");
        ClickMouse(right);
    }
    public static bool SearchTextMatches(int pid, string expected) {
        CheckLibrary(pid);
        uint before = GetClipboardSequenceNumber();
        KeyChord(17,67);
        for (int i=0; i<20 && GetClipboardSequenceNumber()==before; ++i) Thread.Sleep(50);
        CheckLibrary(pid);
        uint owner;
        GetWindowThreadProcessId(GetClipboardOwner(),out owner);
        uint current = GetClipboardSequenceNumber();
        if (current==before || owner!=(uint)pid) return false;
        return Clipboard.GetText()==expected && current==GetClipboardSequenceNumber();
    }

    // The Qt inline editor need not expose UIA Edit/ValuePattern. Verify
    // selected text using the same native clipboard proof as library search.
    public sealed class RenameClipboard : IDisposable {
        readonly int pid;
        readonly DataObject backup;
        bool backedUp;
        uint lastSequence;
        bool changed;
        public RenameClipboard(int enginePid) {
            pid=enginePid;
            lastSequence=GetClipboardSequenceNumber();
            try {
                var original=Clipboard.GetDataObject();
                backup=new DataObject();
                if (original!=null) {
                    foreach (string format in original.GetFormats(false)) {
                        object data=original.GetData(format,false);
                        if (data!=null) backup.SetData(format,false,data);
                    }
                }
                backedUp=lastSequence==GetClipboardSequenceNumber();
            } catch { backedUp=false; }
            lastSequence=GetClipboardSequenceNumber();
        }
        void ObserveClipboard() {
            uint current=GetClipboardSequenceNumber();
            // Clipboard history/remote desktop can update the sequence. Do
            // not restore an outdated snapshot, or make it a rename blocker.
            if (current!=lastSequence) { backedUp=false; lastSequence=current; }
        }
        public bool Matches(string expected) {
            CheckLibrary(pid);
            ObserveClipboard();
            KeyChord(17,65);
            Thread.Sleep(70);
            try { return SearchTextMatches(pid,expected); }
            finally {
                uint owner;
                GetWindowThreadProcessId(GetClipboardOwner(),out owner);
                if (owner==(uint)pid) {
                    uint current=GetClipboardSequenceNumber();
                    changed=changed || current!=lastSequence;
                    lastSequence=current;
                }
            }
        }
        public void Paste(string text) {
            CheckLibrary(pid);
            ObserveClipboard();
            Clipboard.SetText(text,TextDataFormat.UnicodeText);
            lastSequence=GetClipboardSequenceNumber();
            changed=true;
            CheckLibrary(pid);
            if (GetClipboardSequenceNumber()!=lastSequence || Clipboard.GetText()!=text)
                throw new InvalidOperationException("Rename paste text changed before delivery.");
            KeyChord(17,86);
            Thread.Sleep(200);
        }
        public void Dispose() {
            // Never replace a clipboard that has changed since our last use.
            if (!changed || !backedUp || GetClipboardSequenceNumber()!=lastSequence) return;
            try {
                if (backup.GetFormats(false).Length==0) Clipboard.Clear();
                else Clipboard.SetDataObject(backup,true);
            } catch { /* Clipboard restoration is best effort. */ }
        }
    }

    public static Point SearchPoint(Rectangle sidebar, Rectangle filter) {
        int width = filter.Left - sidebar.Left;
        if (filter.Width <= 0 || filter.Height <= 0 || width < 2 * filter.Height ||
            filter.Right > sidebar.Right || filter.Bottom != sidebar.Top)
            throw new InvalidOperationException("Library search geometry unavailable.");
        return new Point(sidebar.Left + width / 3, filter.Top + filter.Height / 2);
    }

    public static Point FocusLibrarySearch(int pid) {
        var sidebar = PlaylistRegion(pid);
        var hwnd = System.Diagnostics.Process.GetProcessById(pid).MainWindowHandle;
        var root = AutomationElement.FromHandle(hwnd);
        var b = Anchor(root, "FilterBoxButton").Current.BoundingRectangle;
        var filter = Rectangle.FromLTRB((int)Math.Ceiling(b.Left), (int)Math.Ceiling(b.Top),
                                        (int)Math.Floor(b.Right), (int)Math.Ceiling(b.Bottom));
        var point = SearchPoint(sidebar, filter);
        CheckNavigationPoint(pid, point);
        if (GetForegroundWindow() != hwnd || GetAncestor(WindowFromPoint(point), 2) != hwnd ||
            Cursor.Position != point || CurrentModifiers() != Keys.None ||
            Anchor(root, "FilterBoxButton").Current.BoundingRectangle != b)
            throw new InvalidOperationException("Library moved or covered before focus.");
        ClickMouse(false);
        return point;
    }

    public static Point FirstTrackPoint(Rectangle client, Rectangle sidebar, int rowHeight) {
        var point = new Point(sidebar.Right + (client.Right-sidebar.Right)/4,
            sidebar.Top+rowHeight/2);
        if (!client.Contains(sidebar) || !client.Contains(point) || point.X <= sidebar.Right || rowHeight<=0)
            throw new InvalidOperationException("Track table geometry unavailable.");
        return point;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct CursorInfo { public int size, flags; public IntPtr cursor; public Point position; }
    [DllImport("user32.dll")] static extern bool GetCursorInfo(ref CursorInfo info);
    [DllImport("user32.dll")] static extern IntPtr LoadCursor(IntPtr instance, IntPtr name);
    static bool HorizontalResizeCursor() {
        var info = new CursorInfo(); info.size = Marshal.SizeOf(typeof(CursorInfo));
        var horizontal = LoadCursor(IntPtr.Zero, new IntPtr(32644)); // IDC_SIZEWE
        return horizontal != IntPtr.Zero && GetCursorInfo(ref info) && info.cursor == horizontal;
    }
    static int Luminance(Color color) {
        return (77*color.R + 150*color.G + 29*color.B)/256;
    }
    // The FilterBox right edge is the layout anchor. A persistent narrow seam
    // confirms the splitter even when Qt or Remote Desktop uses a custom cursor.
    // Return only pixels of a single seam close to the anchor, not table borders.
    public static int[] SidebarDividerColumns(Bitmap strip, int expected) {
        var hits = new List<int>();
        if (strip == null || strip.Height < 20) return hits.ToArray();
        int step = Math.Max(1,strip.Height/160);
        for (int x=Math.Max(3,expected-4); x<=Math.Min(strip.Width-4,expected+4); ++x) {
            int dark=0, count=0;
            for (int y=0;y<strip.Height;y+=step) {
                int flank=Math.Min(Luminance(strip.GetPixel(x-3,y)),Luminance(strip.GetPixel(x+3,y)));
                if (flank-Luminance(strip.GetPixel(x,y))>=3) ++dark;
                ++count;
            }
            if (dark*100>=count*72) hits.Add(x);
        }
        if (hits.Count==0 || hits[hits.Count-1]-hits[0]>4) return new int[0];
        for (int i=1;i<hits.Count;++i) if (hits[i]-hits[i-1]>1) return new int[0];
        // Prefer the inside edge of the anchored separator; it is typically
        // the one-pixel hit area of Qt's splitter handle.
        hits.Sort(delegate(int a,int b) {
            return Math.Abs(a-(expected-1)).CompareTo(Math.Abs(b-(expected-1)));
        });
        return hits.ToArray();
    }
    public static bool SidebarWidthIncreased(Rectangle before, Rectangle after) {
        return before.Left==after.Left && after.Width>before.Width+3;
    }
    static Rectangle DragSidebar(int pid, IntPtr hwnd, Rectangle region, Point start, int delta) {
        var finish=new Point(start.X+delta,start.Y);
        var client=ClientArea(hwnd);
        if (!client.Contains(start) || !client.Contains(finish) || !OwnsPoint(pid,start) || !OwnsPoint(pid,finish))
            throw new InvalidOperationException("Sidebar splitter is not on the unobscured Engine DJ desktop.");
        if (!region.Equals(PlaylistRegion(pid)))
            throw new InvalidOperationException("Sidebar geometry changed before resize.");
        CheckLibrary(pid);
        CheckNavigationPoint(pid,start); Thread.Sleep(60); CheckLibrary(pid);
        if (Cursor.Position!=start || GetForegroundWindow()!=hwnd || !OwnsPoint(pid,start))
            throw new InvalidOperationException("Sidebar splitter moved or user input detected.");
        Mouse(2);
        try {
            Thread.Sleep(60);
            var previous=start;
            for (int step=1;step<=8;++step) {
                if (GetForegroundWindow()!=hwnd || Cursor.Position!=previous || CurrentModifiers()!=Keys.None)
                    throw new InvalidOperationException("Engine DJ lost focus or user input detected during sidebar resize.");
                var next=new Point(start.X+delta*step/8,start.Y);
                if (!MoveCursor(next.X,next.Y)) throw new InvalidOperationException("Sidebar resize pointer failed.");
                previous=next; Thread.Sleep(25);
            }
        } finally { Mouse(4); }
        Thread.Sleep(300); CheckLibrary(pid);
        return PlaylistRegion(pid);
    }
    public static string LastSidebarResizeDiagnostic { get; private set; }
    public static bool WidenPlaylistRegion(int pid, Rectangle region, int requestedWidth) {
        LastSidebarResizeDiagnostic="not attempted";
        CheckLibrary(pid);
        var hwnd=System.Diagnostics.Process.GetProcessById(pid).MainWindowHandle;
        var client=ClientArea(hwnd);
        // Leave the track table usable, even on smaller displays.
        int target=Math.Min(region.Left+requestedWidth,
            Math.Min(client.Left+client.Width*3/5,client.Right-400));
        if (target-region.Right<12) {
            LastSidebarResizeDiagnostic="available width limit";
            return false;
        }
        if (!region.Equals(PlaylistRegion(pid)))
            throw new InvalidOperationException("Sidebar geometry changed before resize.");
        // Keep the OS cursor as a useful fast positive signal, never as the
        // sole authority: Qt can paint an equivalent cursor with another ID.
        int[] offsets={0,1,-1,2,-2,3,-3,4,-4,6,-6,8,-8,12,-12};
        foreach (int y in new int[]{region.Top+region.Height/2,region.Top+12}) {
            foreach (int dx in offsets) {
                var point=new Point(region.Right+dx,y);
                if (!client.Contains(point) || !OwnsPoint(pid,point)) continue;
                CheckNavigationPoint(pid,point); Thread.Sleep(45); CheckLibrary(pid);
                if (Cursor.Position==point && HorizontalResizeCursor()) {
                    var after=DragSidebar(pid,hwnd,region,point,target-region.Right);
                    if (SidebarWidthIncreased(region,after)) {
                        LastSidebarResizeDiagnostic=String.Format("native cursor; width {0} -> {1}",region.Width,after.Width);
                        return true;
                    }
                    if (!region.Equals(after)) {
                        LastSidebarResizeDiagnostic="layout changed without verified widening";
                        return false;
                    }
                    break;
                }
            }
        }
        // No standard resize cursor. Confirm the anchored separator visually
        // and make a short horizontal probe at that exact seam. Never drag a
        // random playlist row or infer success from the injected mouse motion.
        var strip=Rectangle.FromLTRB(region.Right-9,region.Top+12,region.Right+10,region.Bottom-12);
        if (!client.Contains(strip) || strip.Height<20) {
            LastSidebarResizeDiagnostic="splitter strip outside usable client";
            return false;
        }
        int[] columns;
        using (var image=CaptureRegion(strip)) columns=SidebarDividerColumns(image,region.Right-strip.Left);
        if (columns.Length==0) {
            LastSidebarResizeDiagnostic="standard cursor unavailable; no unique visual divider";
            return false;
        }
        var start=Point.Empty;
        int probe=Math.Min(24,target-region.Right);
        var widened=region;
        foreach (int column in columns) {
            // Every retry must still be a pixel of the same visible separator.
            // A failed probe can change the UI; do not use stale geometry.
            int[] current;
            using (var image=CaptureRegion(strip)) current=SidebarDividerColumns(image,region.Right-strip.Left);
            if (Array.IndexOf(current,column)<0) continue;
            start=new Point(strip.Left+column,region.Top+region.Height/2);
            widened=DragSidebar(pid,hwnd,region,start,probe);
            if (SidebarWidthIncreased(region,widened)) break;
            if (!region.Equals(widened)) break;
        }
        if (!SidebarWidthIncreased(region,widened)) {
            LastSidebarResizeDiagnostic=String.Format("visual splitter at X={0}; probe {1}px, width {2} -> {3}",start.X,probe,region.Width,widened.Width);
            return false;
        }
        // The probe established a movable splitter. Re-anchor to the new
        // measured boundary, not the previously requested mouse position.
        int remaining=target-widened.Right;
        if (remaining>=12) {
            var movedStart=new Point(widened.Right+start.X-region.Right,widened.Top+widened.Height/2);
            var final=DragSidebar(pid,hwnd,widened,movedStart,remaining);
            LastSidebarResizeDiagnostic=String.Format("visual splitter at X={0}; verified probe {1} -> {2}; final width {3}",start.X,region.Width,widened.Width,final.Width);
            return SidebarWidthIncreased(region,final);
        }
        LastSidebarResizeDiagnostic=String.Format("visual splitter at X={0}; verified probe {1} -> {2}",start.X,region.Width,widened.Width);
        return true;
    }
    public static void ScrollTree(int pid, Point p, int delta) {
        CheckNavigationPoint(pid,p);
        Send(MouseInput(0x800,0,0,unchecked((uint)delta)));
        Thread.Sleep(260);
    }
    public static void ExpandTreeRow(int pid, Point p) {
        CheckNavigationPoint(pid,p);
        ClickMouse(false); Thread.Sleep(150);
        CheckNavigationPoint(pid,p);
        PressKey(39);
        Thread.Sleep(350);
    }
    public static string Run(string file, int enginePid, string playlist, Func<int,string,Point> resolver) {
        Point target = resolver(enginePid, playlist);
        Application.EnableVisualStyles();
        using (Form form = new Form()) {
            form.Text = "Seventh Sun - Automatic Import Probe";
            form.Size = new Size(460,160); form.StartPosition = FormStartPosition.Manual;
            Rectangle initialArea = Screen.FromPoint(target).WorkingArea;
            form.Location = SourcePosition(initialArea, target, form.Size);
            form.TopMost = true;
            Label label = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter };
            form.Controls.Add(label);
            string result = "Cancelled"; bool armed = false;
            var timer = new System.Windows.Forms.Timer { Interval = 1000 };
            var watchdog = new System.Windows.Forms.Timer { Interval = 3000 };
            watchdog.Tick += delegate { watchdog.Stop(); if (armed) { armed = false; Mouse(4); result = "Cancelled: source did not receive mouse-down"; form.Close(); } };
            label.Text = "Automatic import into " + playlist + ". Do not move the mouse.";
            timer.Tick += delegate {
                timer.Stop();
                try { target = resolver(enginePid, playlist); } catch (Exception ex) { result = "Cancelled: " + ex.Message; form.Close(); return; }
                if (Owner(target) != (uint)enginePid) { result = "Cancelled: target is not Engine DJ"; form.Close(); return; }
                // Move the small source window away from the captured target.
                Rectangle area = Screen.FromPoint(target).WorkingArea;
                try { form.Location = SourcePosition(area, target, form.Size); }
                catch (InvalidOperationException ex) { result = "Cancelled: " + ex.Message; form.Close(); return; }
                form.Refresh();
                Point start = label.PointToScreen(new Point(label.Width/2,label.Height/2));
                if (Owner(start) != (uint)System.Diagnostics.Process.GetCurrentProcess().Id || Owner(target) != (uint)enginePid) {
                    result = "Cancelled: source or target obscured"; form.Close(); return;
                }
                if (CurrentMouseButtons() != MouseButtons.None || !MoveCursor(start.X,start.Y) || Cursor.Position != start) { result = "Cancelled: mouse unavailable"; form.Close(); return; }
                armed = true; watchdog.Start(); Mouse(2);
            };
            label.MouseDown += delegate(object sender, MouseEventArgs e) {
                if (!armed || e.Button != MouseButtons.Left) return;
                armed = false; watchdog.Stop();
                var payload = new DataObject(); var files = new StringCollection(); files.Add(file); payload.SetFileDropList(files);
                bool cancelled = false;
                Thread mover = new Thread(delegate() {
                    try {
                        Thread.Sleep(500);
                        if (Owner(target) != (uint)enginePid || !MoveCursor(target.X,target.Y)) { cancelled = true; Escape(); return; }
                        Thread.Sleep(750);
                        if (Cursor.Position != target || Owner(target) != (uint)enginePid) { cancelled = true; Escape(); }
                    } finally { Mouse(4); }
                });
                mover.IsBackground = true; mover.Start();
                try { var effect = label.DoDragDrop(payload, DragDropEffects.Copy); mover.Join(); result = cancelled ? "Cancelled: target changed" : "OLE result: " + effect; }
                finally { Mouse(4); form.Close(); }
            };
            form.Shown += delegate { timer.Start(); };
            using (timer) using (watchdog) { Application.Run(form); }
            return result;
        }
    }
}
