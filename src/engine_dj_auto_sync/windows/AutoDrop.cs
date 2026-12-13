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
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
    [DllImport("user32.dll")] static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    [DllImport("user32.dll")]
    static extern bool ShowWindowAsync(IntPtr h, int cmd);

    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr h);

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
        if (!IsCaption(hwnd, point) || Control.MouseButtons != MouseButtons.None ||
            Control.ModifierKeys != Keys.None || !SetCursorPos(point.X, point.Y)) return false;
        Thread.Sleep(100);
        if (Cursor.Position != point || !IsCaption(hwnd, point) ||
            Control.MouseButtons != MouseButtons.None || Control.ModifierKeys != Keys.None) return false;
        if (GetForegroundWindow() != hwnd) { Mouse(2); Mouse(4); }
        for (int i=0; i<10 && GetForegroundWindow()!=hwnd; i++) Thread.Sleep(50);
        return GetForegroundWindow()==hwnd;
    }

    public static void ActivateEngineWindow(int pid) {
        using (var process = System.Diagnostics.Process.GetProcessById(pid)) {
            process.Refresh();
            IntPtr hwnd = process.MainWindowHandle;

            if (hwnd == IntPtr.Zero)
                throw new InvalidOperationException(
                    "Engine DJ main window unavailable.");

            if (IsIconic(hwnd)) {
                ShowWindowAsync(hwnd, 9);
                Thread.Sleep(500);
            }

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
    static void Escape() { keybd_event(27,0,0,UIntPtr.Zero); keybd_event(27,0,2,UIntPtr.Zero); }
    static void Mouse(uint flag) { mouse_event(flag,0,0,0,UIntPtr.Zero); }
    static void CheckNavigationPoint(int pid, Point p) {
        uint foregroundPid;
        GetWindowThreadProcessId(GetForegroundWindow(), out foregroundPid);
        if (foregroundPid != (uint)pid || Owner(p) != (uint)pid || Control.MouseButtons != MouseButtons.None)
            throw new InvalidOperationException("Playlist navigation requires an unobscured Engine DJ desktop.");
        if (!SetCursorPos(p.X,p.Y)) throw new InvalidOperationException("Could not position cursor.");
    }
    [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] static extern IntPtr GetClipboardOwner();
    public static void CheckLibrary(int pid) {
        if (GetForegroundWindow() != System.Diagnostics.Process.GetProcessById(pid).MainWindowHandle ||
            Control.ModifierKeys != Keys.None || Control.MouseButtons != MouseButtons.None)
            throw new InvalidOperationException("Engine DJ lost focus or user input detected.");
    }
    public static void LibraryClick(int pid, Point point, bool right) {
        CheckLibrary(pid);
        CheckNavigationPoint(pid,point);
        CheckLibrary(pid);
        if (Cursor.Position != point || GetAncestor(WindowFromPoint(point),2) != GetForegroundWindow())
            throw new InvalidOperationException("Library click target changed.");
        Mouse(right ? 8u : 2u); Mouse(right ? 16u : 4u);
    }
    public static bool SearchTextMatches(int pid, string expected) {
        CheckLibrary(pid);
        uint before = GetClipboardSequenceNumber();
        SendKeys.SendWait("^c");
        for (int i=0; i<20 && GetClipboardSequenceNumber()==before; ++i) Thread.Sleep(50);
        CheckLibrary(pid);
        uint owner;
        GetWindowThreadProcessId(GetClipboardOwner(),out owner);
        uint current = GetClipboardSequenceNumber();
        if (current==before || owner!=(uint)pid) return false;
        return Clipboard.GetText()==expected && current==GetClipboardSequenceNumber();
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
            Cursor.Position != point || Control.ModifierKeys != Keys.None ||
            Anchor(root, "FilterBoxButton").Current.BoundingRectangle != b)
            throw new InvalidOperationException("Library moved or covered before focus.");
        Mouse(2); Mouse(4);
        return point;
    }

    public static void ScrollTree(int pid, Point p, int delta) {
        CheckNavigationPoint(pid,p);
        mouse_event(0x800,0,0,unchecked((uint)delta),UIntPtr.Zero);
        Thread.Sleep(260);
    }
    public static void ExpandTreeRow(int pid, Point p) {
        CheckNavigationPoint(pid,p);
        Mouse(2); Mouse(4); Thread.Sleep(150);
        CheckNavigationPoint(pid,p);
        keybd_event(39,0,0,UIntPtr.Zero); keybd_event(39,0,2,UIntPtr.Zero);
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
                if (Control.MouseButtons != MouseButtons.None || !SetCursorPos(start.X,start.Y) || Cursor.Position != start) { result = "Cancelled: mouse unavailable"; form.Close(); return; }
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
                        if (Owner(target) != (uint)enginePid || !SetCursorPos(target.X,target.Y)) { cancelled = true; Escape(); return; }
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
