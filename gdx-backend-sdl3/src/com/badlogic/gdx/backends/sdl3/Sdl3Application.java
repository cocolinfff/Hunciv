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

import static org.lwjgl.sdl.SDLEvents.*;
import static org.lwjgl.sdl.SDLHints.*;
import static org.lwjgl.sdl.SDLInit.*;
import static org.lwjgl.sdl.SDLVideo.*;

import java.io.File;

import org.lwjgl.opengl.GL;
import org.lwjgl.opengl.GL11;
import org.lwjgl.sdl.SDL_Event;
import org.lwjgl.sdl.SDL_WindowEvent;
import org.lwjgl.system.FunctionProvider;

import com.badlogic.gdx.Application;
import com.badlogic.gdx.ApplicationListener;
import com.badlogic.gdx.ApplicationLogger;
import com.badlogic.gdx.Audio;
import com.badlogic.gdx.Files;
import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.Graphics;
import com.badlogic.gdx.Input;
import com.badlogic.gdx.LifecycleListener;
import com.badlogic.gdx.Net;
import com.badlogic.gdx.Preferences;
import com.badlogic.gdx.backends.sdl3.audio.OpenALSdl3Audio;
import com.badlogic.gdx.backends.sdl3.audio.Sdl3Audio;
import com.badlogic.gdx.backends.sdl3.audio.mock.MockAudio;
import com.badlogic.gdx.graphics.glutils.GLVersion;
import com.badlogic.gdx.utils.Array;
import com.badlogic.gdx.utils.Clipboard;
import com.badlogic.gdx.utils.GdxRuntimeException;
import com.badlogic.gdx.utils.ObjectMap;

/** Derived from Lwjgl3Application and Lwjgl3Window, merged.
 *
 * There is exactly one window: the XComponent the ArkTS host created. SDL's
 * OpenHarmony driver adopts it during SDL_CreateWindow, so the multi-window
 * bookkeeping, the shared-context dance and the per-window runnable queues of
 * the desktop backend all collapse away.
 *
 * GLFW pushes events through callbacks; SDL hands them to whoever polls. The
 * loop therefore pumps the queue itself and routes each event to the input or
 * to the window state machine. */
public class Sdl3Application implements Application {
	private final Sdl3ApplicationConfiguration config;
	private final ApplicationListener listener;
	private final Array<LifecycleListener> lifecycleListeners = new Array<>();
	private final Array<Runnable> runnables = new Array<>();
	private final Array<Runnable> executedRunnables = new Array<>();
	private final ObjectMap<String, Preferences> preferences = new ObjectMap<>();

	private long windowHandle;
	private long glContext;
	private Sdl3Graphics graphics;
	private Sdl3Input input;
	private Sdl3Audio audio;
	private Files files;
	private Net net;
	private Clipboard clipboard;
	private Sync sync;

	private int logLevel = LOG_INFO;
	private ApplicationLogger applicationLogger;
	private volatile boolean running = true;
	private boolean listenerInitialized;
	private boolean iconified;
	private boolean focused = true;
	private boolean requestRendering;

	private final SDL_Event event = SDL_Event.calloc();

	public Sdl3Application (ApplicationListener listener) {
		this(listener, new Sdl3ApplicationConfiguration());
	}

	public Sdl3Application (ApplicationListener listener, Sdl3ApplicationConfiguration config) {
		Sdl3NativesLoader.load();
		setApplicationLogger(new Sdl3ApplicationLogger());

		this.config = config.copy();
		this.listener = listener;
		if (this.config.title.isEmpty()) this.config.title = listener.getClass().getSimpleName();

		Gdx.app = this;
		this.audio = createAudio(this.config);
		Gdx.audio = audio;
		this.files = Gdx.files = createFiles();
		this.net = Gdx.net = new Sdl3Net(this.config);
		this.clipboard = new Sdl3Clipboard();
		this.sync = new Sync();

		try {
			createWindow();
			loop();
		} catch (Throwable t) {
			if (t instanceof RuntimeException)
				throw (RuntimeException)t;
			else
				throw new GdxRuntimeException(t);
		} finally {
			cleanup();
		}
	}

	private void createWindow () {
		// ArkTS and the game reach libSDL3.so through different linker namespaces, so
		// the file is mapped twice and SDL_MainIsReady exists twice. SDL_RunApp opened
		// the gate on the ArkTS copy; this copy owns the window and needs its own.
		org.lwjgl.sdl.SDLMain.SDL_SetMainReady();
		if (!SDL_Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_EVENTS))
			throw new GdxRuntimeException("SDL_Init failed: " + org.lwjgl.sdl.SDLError.SDL_GetError());

		// Touch must not synthesise mouse events: Unciv drives its own gesture
		// handling and would see every tap twice.
		SDL_SetHint(SDL_HINT_TOUCH_MOUSE_EVENTS, "0");
		SDL_SetHint(SDL_HINT_MOUSE_TOUCH_EVENTS, "0");

		SDL_GL_SetAttribute(SDL_GL_RED_SIZE, config.r);
		SDL_GL_SetAttribute(SDL_GL_GREEN_SIZE, config.g);
		SDL_GL_SetAttribute(SDL_GL_BLUE_SIZE, config.b);
		SDL_GL_SetAttribute(SDL_GL_ALPHA_SIZE, config.a);
		SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, config.depth);
		SDL_GL_SetAttribute(SDL_GL_STENCIL_SIZE, config.stencil);
		SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 1);
		if (config.samples > 0) {
			SDL_GL_SetAttribute(SDL_GL_MULTISAMPLEBUFFERS, 1);
			SDL_GL_SetAttribute(SDL_GL_MULTISAMPLESAMPLES, config.samples);
		}
		// The OpenHarmony driver only loads libGLESv3.so for an ES profile with
		// major > 1; any other profile leaves the GL library unset and window
		// creation fails with "Could not initialize OpenGL / GLES library".
		SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_ES);
		SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, config.gles30ContextMajorVersion);
		SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, config.gles30ContextMinorVersion);

		long flags = SDL_WINDOW_OPENGL | SDL_WINDOW_HIGH_PIXEL_DENSITY;
		if (config.resizable) flags |= SDL_WINDOW_RESIZABLE;
		if (!config.decorated) flags |= SDL_WINDOW_BORDERLESS;
		if (!config.initialVisible) flags |= SDL_WINDOW_HIDDEN;
		if (config.fullscreen) flags |= SDL_WINDOW_FULLSCREEN;
		if (config.transparentFramebuffer) flags |= SDL_WINDOW_TRANSPARENT;

		windowHandle = SDL_CreateWindow(config.title, config.width, config.height, flags);
		if (windowHandle == 0)
			throw new GdxRuntimeException("SDL_CreateWindow failed: " + org.lwjgl.sdl.SDLError.SDL_GetError());

		glContext = SDL_GL_CreateContext(windowHandle);
		if (glContext == 0)
			throw new GdxRuntimeException("SDL_GL_CreateContext failed: " + org.lwjgl.sdl.SDLError.SDL_GetError());
		if (!SDL_GL_MakeCurrent(windowHandle, glContext))
			throw new GdxRuntimeException("SDL_GL_MakeCurrent failed: " + org.lwjgl.sdl.SDLError.SDL_GetError());
		SDL_GL_SetSwapInterval(config.vSyncEnabled ? 1 : 0);

		// There is no glX or wgl here. SDL already resolved the GLES library, so
		// hand LWJGL its proc loader rather than letting it hunt for libGL.so.
		GL.create((FunctionProvider)name -> SDL_GL_GetProcAddress(name));
		// forwardCompatible: this is a GLES context, so the fixed-function entry points
		// LWJGL probes first do not exist. Without the flag check_GL11 short-circuits on
		// them and leaves every GL11 slot -- glGetString included -- pointing at the abort.
		GL.createCapabilities(true);

		this.input = new Sdl3Input(this);
		this.graphics = new Sdl3Graphics(this);
		makeCurrent();

		String version = GL11.glGetString(GL11.GL_VERSION);
		GLVersion glVersion = new GLVersion(ApplicationType.Desktop, version,
			GL11.glGetString(GL11.GL_VENDOR), GL11.glGetString(GL11.GL_RENDERER));
		if (!glVersion.isVersionEqualToOrHigher(2, 0))
			throw new GdxRuntimeException("GLES 2.0 or higher is required, got: " + version);

		if (config.initialVisible) SDL_ShowWindow(windowHandle);

		// Two clears so the first visible frame is not whatever the surface held.
		for (int i = 0; i < 2; i++) {
			graphics.gl20.glClearColor(0, 0, 0, 1);
			graphics.gl20.glClear(GL11.GL_COLOR_BUFFER_BIT);
			SDL_GL_SwapWindow(windowHandle);
		}
	}

	private void makeCurrent () {
		Gdx.graphics = graphics;
		Gdx.gl32 = graphics.getGL32();
		Gdx.gl31 = Gdx.gl32 != null ? Gdx.gl32 : graphics.getGL31();
		Gdx.gl30 = Gdx.gl31 != null ? Gdx.gl31 : graphics.getGL30();
		Gdx.gl20 = Gdx.gl30 != null ? Gdx.gl30 : graphics.getGL20();
		Gdx.gl = Gdx.gl20;
		Gdx.input = input;
	}

	protected void loop () {
		while (running) {
			audio.update();

			if (!listenerInitialized) {
				listener.create();
				listener.resize(graphics.getWidth(), graphics.getHeight());
				listenerInitialized = true;
			}

			pumpEvents();

			synchronized (runnables) {
				executedRunnables.addAll(runnables);
				runnables.clear();
			}
			boolean shouldRender = executedRunnables.size > 0 || graphics.isContinuousRendering();
			for (Runnable runnable : executedRunnables)
				runnable.run();
			executedRunnables.clear();

			if (!iconified) input.update();

			synchronized (this) {
				shouldRender |= requestRendering && !iconified;
				requestRendering = false;
			}

			if (shouldRender) {
				graphics.update();
				listener.render();
				SDL_GL_SwapWindow(windowHandle);
			}

			if (!iconified) input.prepareNext();

			if (!shouldRender) {
				try {
					Thread.sleep(1000 / config.idleFPS);
				} catch (InterruptedException ignored) {
				}
			} else if (config.foregroundFPS > 0) {
				sync.sync(config.foregroundFPS);
			}
		}
	}

	private void pumpEvents () {
		while (SDL_PollEvent(event)) {
			int type = event.type();
			if (type == SDL_EVENT_QUIT) {
				running = false;
				continue;
			}
			if (type >= SDL_EVENT_WINDOW_FIRST && type <= SDL_EVENT_WINDOW_LAST) {
				windowEvent(event.window());
				continue;
			}
			input.processEvent(event);
		}
	}

	private void windowEvent (SDL_WindowEvent window) {
		switch (window.type()) {
		case SDL_EVENT_WINDOW_CLOSE_REQUESTED:
			running = false;
			break;
		case SDL_EVENT_WINDOW_RESIZED:
		case SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED:
			graphics.updateFramebufferInfo();
			graphics.gl20.glViewport(0, 0, graphics.getBackBufferWidth(), graphics.getBackBufferHeight());
			if (listenerInitialized) listener.resize(graphics.getWidth(), graphics.getHeight());
			requestRendering();
			break;
		case SDL_EVENT_WINDOW_MINIMIZED:
			iconified = true;
			if (config.pauseWhenMinimized) pauseListeners();
			break;
		case SDL_EVENT_WINDOW_RESTORED:
		case SDL_EVENT_WINDOW_MAXIMIZED:
			if (iconified) {
				iconified = false;
				if (config.pauseWhenMinimized) resumeListeners();
			}
			requestRendering();
			break;
		case SDL_EVENT_WINDOW_FOCUS_GAINED:
			focused = true;
			if (config.pauseWhenLostFocus) resumeListeners();
			requestRendering();
			break;
		case SDL_EVENT_WINDOW_FOCUS_LOST:
			focused = false;
			if (config.pauseWhenLostFocus) pauseListeners();
			break;
		case SDL_EVENT_WINDOW_EXPOSED:
			requestRendering();
			break;
		}
	}

	private void pauseListeners () {
		synchronized (lifecycleListeners) {
			for (LifecycleListener l : lifecycleListeners)
				l.pause();
		}
		if (listenerInitialized) listener.pause();
	}

	private void resumeListeners () {
		synchronized (lifecycleListeners) {
			for (LifecycleListener l : lifecycleListeners)
				l.resume();
		}
		if (listenerInitialized) listener.resume();
		graphics.resetDeltaTime();
	}

	private void cleanup () {
		if (listenerInitialized) {
			synchronized (lifecycleListeners) {
				for (LifecycleListener l : lifecycleListeners) {
					l.pause();
					l.dispose();
				}
			}
			lifecycleListeners.clear();
			listener.pause();
			listener.dispose();
		}
		Sdl3Cursor.disposeSystemCursors();
		if (audio != null) audio.dispose();
		if (input != null) input.dispose();
		if (graphics != null) graphics.dispose();
		event.free();
		if (glContext != 0) {
			SDL_GL_MakeCurrent(0, 0);
			SDL_GL_DestroyContext(glContext);
			glContext = 0;
		}
		if (windowHandle != 0) {
			SDL_DestroyWindow(windowHandle);
			windowHandle = 0;
		}
		SDL_Quit();
	}

	/** The XComponent surface handle. Package-private: only the backend needs it. */
	public long getWindowHandle () {
		return windowHandle;
	}

	public Sdl3ApplicationConfiguration getConfig () {
		return config;
	}

	public boolean isIconified () {
		return iconified;
	}

	public boolean isFocused () {
		return focused;
	}

	public void requestRendering () {
		synchronized (this) {
			requestRendering = true;
		}
	}

	protected Sdl3Audio createAudio (Sdl3ApplicationConfiguration config) {
		if (config.disableAudio) return new MockAudio();
		try {
			return new OpenALSdl3Audio(config.audioDeviceSimultaneousSources, config.audioDeviceBufferCount,
				config.audioDeviceBufferSize);
		} catch (Throwable t) {
			log("Sdl3Application", "Couldn't initialize audio, disabling audio", t);
			return new MockAudio();
		}
	}

	protected Files createFiles () {
		return new Sdl3Files();
	}

	@Override
	public ApplicationListener getApplicationListener () {
		return listener;
	}

	@Override
	public Sdl3Graphics getGraphics () {
		return graphics;
	}

	@Override
	public Audio getAudio () {
		return audio;
	}

	@Override
	public Sdl3Input getInput () {
		return input;
	}

	@Override
	public Files getFiles () {
		return files;
	}

	@Override
	public Net getNet () {
		return net;
	}

	@Override
	public void debug (String tag, String message) {
		if (logLevel >= LOG_DEBUG) getApplicationLogger().debug(tag, message);
	}

	@Override
	public void debug (String tag, String message, Throwable exception) {
		if (logLevel >= LOG_DEBUG) getApplicationLogger().debug(tag, message, exception);
	}

	@Override
	public void log (String tag, String message) {
		if (logLevel >= LOG_INFO) getApplicationLogger().log(tag, message);
	}

	@Override
	public void log (String tag, String message, Throwable exception) {
		if (logLevel >= LOG_INFO) getApplicationLogger().log(tag, message, exception);
	}

	@Override
	public void error (String tag, String message) {
		if (logLevel >= LOG_ERROR) getApplicationLogger().error(tag, message);
	}

	@Override
	public void error (String tag, String message, Throwable exception) {
		if (logLevel >= LOG_ERROR) getApplicationLogger().error(tag, message, exception);
	}

	@Override
	public void setLogLevel (int logLevel) {
		this.logLevel = logLevel;
	}

	@Override
	public int getLogLevel () {
		return logLevel;
	}

	@Override
	public void setApplicationLogger (ApplicationLogger applicationLogger) {
		this.applicationLogger = applicationLogger;
	}

	@Override
	public ApplicationLogger getApplicationLogger () {
		return applicationLogger;
	}

	@Override
	public ApplicationType getType () {
		return config.applicationType;
	}

	@Override
	public int getVersion () {
		return config.version;
	}

	@Override
	public long getJavaHeap () {
		return Runtime.getRuntime().totalMemory() - Runtime.getRuntime().freeMemory();
	}

	@Override
	public long getNativeHeap () {
		return getJavaHeap();
	}

	@Override
	public Preferences getPreferences (String name) {
		Preferences prefs = preferences.get(name);
		if (prefs == null) {
			prefs = new Sdl3Preferences(
				new Sdl3FileHandle(new File(config.preferencesDirectory, name), config.preferencesFileType));
			preferences.put(name, prefs);
		}
		return prefs;
	}

	@Override
	public Clipboard getClipboard () {
		return clipboard;
	}

	@Override
	public void postRunnable (Runnable runnable) {
		synchronized (runnables) {
			runnables.add(runnable);
		}
	}

	@Override
	public void exit () {
		running = false;
	}

	@Override
	public void addLifecycleListener (LifecycleListener listener) {
		synchronized (lifecycleListeners) {
			lifecycleListeners.add(listener);
		}
	}

	@Override
	public void removeLifecycleListener (LifecycleListener listener) {
		synchronized (lifecycleListeners) {
			lifecycleListeners.removeValue(listener, true);
		}
	}
}