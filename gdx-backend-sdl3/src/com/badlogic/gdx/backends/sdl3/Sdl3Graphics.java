/*******************************************************************************
 * Copyright 2011 See AUTHORS file.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 ******************************************************************************/

package com.badlogic.gdx.backends.sdl3;

import static org.lwjgl.sdl.SDLVideo.*;

import java.nio.IntBuffer;

import org.lwjgl.BufferUtils;
import org.lwjgl.PointerBuffer;
import org.lwjgl.opengl.GL11;
import org.lwjgl.sdl.SDL_DisplayMode;
import org.lwjgl.sdl.SDL_Rect;

import com.badlogic.gdx.AbstractGraphics;
import com.badlogic.gdx.Application;
import com.badlogic.gdx.graphics.Cursor;
import com.badlogic.gdx.graphics.Cursor.SystemCursor;
import com.badlogic.gdx.graphics.GL20;
import com.badlogic.gdx.graphics.GL30;
import com.badlogic.gdx.graphics.GL31;
import com.badlogic.gdx.graphics.GL32;
import com.badlogic.gdx.graphics.Pixmap;
import com.badlogic.gdx.graphics.glutils.GLVersion;
import com.badlogic.gdx.graphics.glutils.HdpiMode;
import com.badlogic.gdx.utils.Disposable;
import com.badlogic.gdx.utils.GdxRuntimeException;

/** Derived from Lwjgl3Graphics. The GL bindings are unchanged -- only the window,
 * monitor and framebuffer queries move from GLFW to SDL3. */
public class Sdl3Graphics extends AbstractGraphics implements Disposable {
	private final Sdl3Application app;
	private final Sdl3ApplicationConfiguration config;

	GL20 gl20;
	private GL30 gl30;
	private GL31 gl31;
	private GL32 gl32;
	private GLVersion glVersion;

	private volatile int backBufferWidth;
	private volatile int backBufferHeight;
	private volatile int logicalWidth;
	private volatile int logicalHeight;
	private volatile boolean isContinuous = true;
	private BufferFormat bufferFormat;

	private long lastFrameTime = -1;
	private float deltaTime;
	private boolean resetDeltaTime;
	private long frameId;
	private long frameCounterStart;
	private int frames;
	private int fps;

	private final IntBuffer tmpW = BufferUtils.createIntBuffer(1);
	private final IntBuffer tmpH = BufferUtils.createIntBuffer(1);

	Sdl3Graphics (Sdl3Application app) {
		this.app = app;
		this.config = app.getConfig();

		switch (config.glEmulation) {
		case GL32:
			gl20 = gl30 = gl31 = gl32 = new Sdl3GL32();
			break;
		case GL31:
			gl20 = gl30 = gl31 = new Sdl3GL31();
			break;
		case GL30:
			gl20 = gl30 = new Sdl3GL30();
			break;
		case GL20:
			gl20 = new Sdl3GL20();
			break;
		default:
			throw new GdxRuntimeException("unsupported GL emulation: " + config.glEmulation);
		}

		updateFramebufferInfo();
		initiateGL();
	}

	private void initiateGL () {
		String version = gl20.glGetString(GL11.GL_VERSION);
		String vendor = gl20.glGetString(GL11.GL_VENDOR);
		String renderer = gl20.glGetString(GL11.GL_RENDERER);
		glVersion = new GLVersion(Application.ApplicationType.Desktop, version, vendor, renderer);
		if (config.debug) {
			config.debugStream.println("GL version : " + version);
			config.debugStream.println("GL vendor  : " + vendor);
			config.debugStream.println("GL renderer: " + renderer);
		}
	}

	void updateFramebufferInfo () {
		long window = app.getWindowHandle();
		if (SDL_GetWindowSizeInPixels(window, tmpW, tmpH)) {
			backBufferWidth = tmpW.get(0);
			backBufferHeight = tmpH.get(0);
		}
		if (SDL_GetWindowSize(window, tmpW, tmpH)) {
			logicalWidth = tmpW.get(0);
			logicalHeight = tmpH.get(0);
		}
		bufferFormat = new BufferFormat(config.r, config.g, config.b, config.a, config.depth, config.stencil,
			config.samples, false);
	}

	void update () {
		long time = System.nanoTime();
		if (lastFrameTime == -1 || lastFrameTime > time) lastFrameTime = time;
		if (resetDeltaTime) {
			resetDeltaTime = false;
			deltaTime = 0;
		} else {
			deltaTime = (time - lastFrameTime) / 1000000000.0f;
		}
		lastFrameTime = time;

		if (time - frameCounterStart >= 1000000000) {
			fps = frames;
			frames = 0;
			frameCounterStart = time;
		}
		frames++;
		frameId++;
	}

	@Override
	public boolean isGL30Available () {
		return gl30 != null;
	}

	@Override
	public boolean isGL31Available () {
		return gl31 != null;
	}

	@Override
	public boolean isGL32Available () {
		return gl32 != null;
	}

	@Override
	public GL20 getGL20 () {
		return gl20;
	}

	@Override
	public GL30 getGL30 () {
		return gl30;
	}

	@Override
	public GL31 getGL31 () {
		return gl31;
	}

	@Override
	public GL32 getGL32 () {
		return gl32;
	}

	@Override
	public void setGL20 (GL20 gl20) {
		this.gl20 = gl20;
	}

	@Override
	public void setGL30 (GL30 gl30) {
		this.gl30 = gl30;
	}

	@Override
	public void setGL31 (GL31 gl31) {
		this.gl31 = gl31;
	}

	@Override
	public void setGL32 (GL32 gl32) {
		this.gl32 = gl32;
	}

	@Override
	public int getWidth () {
		return config.hdpiMode == HdpiMode.Pixels ? backBufferWidth : logicalWidth;
	}

	@Override
	public int getHeight () {
		return config.hdpiMode == HdpiMode.Pixels ? backBufferHeight : logicalHeight;
	}

	@Override
	public int getBackBufferWidth () {
		return backBufferWidth;
	}

	@Override
	public int getBackBufferHeight () {
		return backBufferHeight;
	}

	public int getLogicalWidth () {
		return logicalWidth;
	}

	public int getLogicalHeight () {
		return logicalHeight;
	}

	@Override
	public long getFrameId () {
		return frameId;
	}

	@Override
	public float getDeltaTime () {
		return deltaTime;
	}

	public void resetDeltaTime () {
		resetDeltaTime = true;
	}

	@Override
	public int getFramesPerSecond () {
		return fps;
	}

	@Override
	public GraphicsType getType () {
		return GraphicsType.LWJGL3;
	}

	@Override
	public GLVersion getGLVersion () {
		return glVersion;
	}

	/** SDL exposes a content scale, not a physical size, so density is expressed
	 * against a 96 dpi baseline. Nothing in Unciv sizes UI from millimetres. */
	@Override
	public float getPpiX () {
		return 96f * SDL_GetDisplayContentScale(getSdlDisplayId());
	}

	@Override
	public float getPpiY () {
		return getPpiX();
	}

	@Override
	public float getPpcX () {
		return getPpiX() / 2.54f;
	}

	@Override
	public float getPpcY () {
		return getPpiY() / 2.54f;
	}

	@Override
	public boolean supportsDisplayModeChange () {
		return true;
	}

	private int getSdlDisplayId () {
		return SDL_GetDisplayForWindow(app.getWindowHandle());
	}

	@Override
	public Monitor getPrimaryMonitor () {
		return toMonitor(SDL_GetPrimaryDisplay());
	}

	@Override
	public Monitor getMonitor () {
		return toMonitor(getSdlDisplayId());
	}

	@Override
	public Monitor[] getMonitors () {
		IntBuffer ids = SDL_GetDisplays();
		if (ids == null) return new Monitor[] {getPrimaryMonitor()};
		Monitor[] monitors = new Monitor[ids.remaining()];
		for (int i = 0; i < monitors.length; i++)
			monitors[i] = toMonitor(ids.get(i));
		return monitors;
	}

	static Sdl3Monitor toMonitor (int displayId) {
		try (SDL_Rect bounds = SDL_Rect.calloc()) {
			if (!SDL_GetDisplayBounds(displayId, bounds)) return new Sdl3Monitor(displayId, 0, 0, "display " + displayId);
			return new Sdl3Monitor(displayId, bounds.x(), bounds.y(), SDL_GetDisplayName(displayId));
		}
	}

	@Override
	public DisplayMode[] getDisplayModes () {
		return getDisplayModes(getMonitor());
	}

	@Override
	public DisplayMode[] getDisplayModes (Monitor monitor) {
		int id = ((Sdl3Monitor)monitor).displayId;
		PointerBuffer modes = SDL_GetFullscreenDisplayModes(id);
		if (modes == null || modes.remaining() == 0) return new DisplayMode[] {getDisplayMode(monitor)};
		DisplayMode[] result = new DisplayMode[modes.remaining()];
		for (int i = 0; i < result.length; i++) {
			SDL_DisplayMode m = SDL_DisplayMode.create(modes.get(i));
			result[i] = new Sdl3DisplayMode(id, m.w(), m.h(), Math.round(m.refresh_rate()), 32);
		}
		return result;
	}

	@Override
	public DisplayMode getDisplayMode () {
		return getDisplayMode(getMonitor());
	}

	@Override
	public DisplayMode getDisplayMode (Monitor monitor) {
		int id = ((Sdl3Monitor)monitor).displayId;
		SDL_DisplayMode m = SDL_GetCurrentDisplayMode(id);
		if (m == null) return new Sdl3DisplayMode(id, logicalWidth, logicalHeight, 60, 32);
		return new Sdl3DisplayMode(id, m.w(), m.h(), Math.round(m.refresh_rate()), 32);
	}

	@Override
	public int getSafeInsetLeft () {
		return 0;
	}

	@Override
	public int getSafeInsetTop () {
		return 0;
	}

	@Override
	public int getSafeInsetBottom () {
		return 0;
	}

	@Override
	public int getSafeInsetRight () {
		return 0;
	}

	@Override
	public boolean setFullscreenMode (DisplayMode displayMode) {
		app.getInput().resetPollingStates();
		try (SDL_Rect bounds = SDL_Rect.calloc()) {
			int id = getSdlDisplayId();
			SDL_GetDisplayBounds(id, bounds);
			// The XComponent is the surface; a mode change is a resize of it, not
			// a monitor switch, so match the requested mode by size.
			PointerBuffer modes = SDL_GetFullscreenDisplayModes(id);
			if (modes != null) {
				for (int i = 0; i < modes.remaining(); i++) {
					SDL_DisplayMode m = SDL_DisplayMode.create(modes.get(i));
					if (m.w() == displayMode.width && m.h() == displayMode.height) {
						SDL_SetWindowFullscreenMode(app.getWindowHandle(), m);
						break;
					}
				}
			}
		}
		boolean ok = SDL_SetWindowFullscreen(app.getWindowHandle(), true);
		updateFramebufferInfo();
		setVSync(config.vSyncEnabled);
		return ok;
	}

	@Override
	public boolean setWindowedMode (int width, int height) {
		app.getInput().resetPollingStates();
		if (isFullscreen()) SDL_SetWindowFullscreen(app.getWindowHandle(), false);
		boolean ok = SDL_SetWindowSize(app.getWindowHandle(), width, height);
		updateFramebufferInfo();
		return ok;
	}

	@Override
	public void setTitle (String title) {
		SDL_SetWindowTitle(app.getWindowHandle(), title == null ? "" : title);
	}

	@Override
	public void setUndecorated (boolean undecorated) {
		config.decorated = !undecorated;
		SDL_SetWindowBordered(app.getWindowHandle(), !undecorated);
	}

	@Override
	public void setResizable (boolean resizable) {
		config.resizable = resizable;
		SDL_SetWindowResizable(app.getWindowHandle(), resizable);
	}

	@Override
	public void setVSync (boolean vsync) {
		config.vSyncEnabled = vsync;
		SDL_GL_SetSwapInterval(vsync ? 1 : 0);
	}

	@Override
	public void setForegroundFPS (int fps) {
		config.foregroundFPS = fps;
	}

	@Override
	public BufferFormat getBufferFormat () {
		return bufferFormat;
	}

	@Override
	public boolean supportsExtension (String extension) {
		String extensions = gl20.glGetString(GL11.GL_EXTENSIONS);
		return extensions != null && (" " + extensions + " ").contains(" " + extension + " ");
	}

	@Override
	public void setContinuousRendering (boolean isContinuous) {
		this.isContinuous = isContinuous;
	}

	@Override
	public boolean isContinuousRendering () {
		return isContinuous;
	}

	@Override
	public void requestRendering () {
		app.requestRendering();
	}

	@Override
	public boolean isFullscreen () {
		return (SDL_GetWindowFlags(app.getWindowHandle()) & SDL_WINDOW_FULLSCREEN) != 0;
	}

	@Override
	public Cursor newCursor (Pixmap pixmap, int xHotspot, int yHotspot) {
		return new Sdl3Cursor(pixmap, xHotspot, yHotspot);
	}

	@Override
	public void setCursor (Cursor cursor) {
		Sdl3Cursor.setCursor((Sdl3Cursor)cursor);
	}

	@Override
	public void setSystemCursor (SystemCursor systemCursor) {
		Sdl3Cursor.setSystemCursor(systemCursor);
	}

	@Override
	public void dispose () {
	}

	public static class Sdl3DisplayMode extends DisplayMode {
		final int displayId;

		Sdl3DisplayMode (int displayId, int width, int height, int refreshRate, int bitsPerPixel) {
			super(width, height, refreshRate, bitsPerPixel);
			this.displayId = displayId;
		}

		public int getDisplayId () {
			return displayId;
		}
	}

	public static class Sdl3Monitor extends Monitor {
		final int displayId;

		Sdl3Monitor (int displayId, int virtualX, int virtualY, String name) {
			super(virtualX, virtualY, name == null ? "display " + displayId : name);
			this.displayId = displayId;
		}

		public int getDisplayId () {
			return displayId;
		}
	}
}