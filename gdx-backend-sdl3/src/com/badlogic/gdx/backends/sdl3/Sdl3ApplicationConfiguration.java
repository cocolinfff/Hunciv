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

import java.io.PrintStream;

import com.badlogic.gdx.Application.ApplicationType;
import com.badlogic.gdx.Files.FileType;
import com.badlogic.gdx.graphics.glutils.HdpiMode;

/** Configuration for {@link Sdl3Application}.
 *
 * Derived from Lwjgl3ApplicationConfiguration. There is one window here: on
 * HarmonyOS it is the XComponent the ArkTS host created, so the multi-window
 * and window-position parts of the desktop configuration have no meaning. */
public class Sdl3ApplicationConfiguration {
	public static PrintStream errorStream = System.err;

	/** Which GL binding to hand to the game. GLES3 is what the platform provides. */
	public enum GLEmulation {
		GL20, GL30, GL31, GL32
	}

	String title = "";
	int width = 1280, height = 720;

	/** Unciv branches on this for input handling and UI scaling. A 2in1 device in
	 * tablet mode wants Android, in PC mode Desktop, so the host decides. */
	ApplicationType applicationType = ApplicationType.Desktop;
	int version = 0;

	boolean disableAudio = false;
	int audioDeviceSimultaneousSources = 16;
	int audioDeviceBufferSize = 512;
	int audioDeviceBufferCount = 9;

	int maxNetThreads = Integer.MAX_VALUE;

	GLEmulation glEmulation = GLEmulation.GL30;
	int gles30ContextMajorVersion = 3;
	int gles30ContextMinorVersion = 0;

	int r = 8, g = 8, b = 8, a = 8;
	int depth = 16, stencil = 0;
	int samples = 0;
	boolean transparentFramebuffer;

	boolean vSyncEnabled = true;
	int idleFPS = 60;
	int foregroundFPS = 0;

	boolean pauseWhenMinimized = true;
	boolean pauseWhenLostFocus = false;

	boolean resizable = true;
	boolean decorated = true;
	boolean initialVisible = true;
	boolean fullscreen = false;

	String preferencesDirectory = ".prefs/";
	FileType preferencesFileType = FileType.External;

	HdpiMode hdpiMode = HdpiMode.Logical;

	boolean debug = false;
	PrintStream debugStream = System.err;

	public void setTitle (String title) {
		this.title = title == null ? "" : title;
	}

	/** Sets what {@code Gdx.app.getType()} reports, and the version number that
	 * goes with it. Unciv reads both to pick its input and UI-scaling paths. */
	public void setApplicationType (ApplicationType type, int version) {
		this.applicationType = type;
		this.version = version;
	}

	/** Initial window size in logical units. The XComponent may already have a
	 * different size; the surface wins and the listener is told via resize(). */
	public void setWindowedMode (int width, int height) {
		this.width = width;
		this.height = height;
	}

	public void setFullscreenMode (boolean fullscreen) {
		this.fullscreen = fullscreen;
	}

	public void setResizable (boolean resizable) {
		this.resizable = resizable;
	}

	public void setDecorated (boolean decorated) {
		this.decorated = decorated;
	}

	public void setInitialVisible (boolean visibility) {
		this.initialVisible = visibility;
	}

	public void disableAudio (boolean disableAudio) {
		this.disableAudio = disableAudio;
	}

	public void setMaxNetThreads (int maxNetThreads) {
		this.maxNetThreads = maxNetThreads;
	}

	public void setAudioConfig (int simultaneousSources, int bufferSize, int bufferCount) {
		this.audioDeviceSimultaneousSources = simultaneousSources;
		this.audioDeviceBufferSize = bufferSize;
		this.audioDeviceBufferCount = bufferCount;
	}

	public void useGL30 (boolean useGL30) {
		this.glEmulation = useGL30 ? GLEmulation.GL30 : GLEmulation.GL20;
	}

	public void setGLEmulation (GLEmulation emulation, int majorVersion, int minorVersion) {
		this.glEmulation = emulation;
		this.gles30ContextMajorVersion = majorVersion;
		this.gles30ContextMinorVersion = minorVersion;
	}

	public void setBackBufferConfig (int r, int g, int b, int a, int depth, int stencil, int samples) {
		this.r = r;
		this.g = g;
		this.b = b;
		this.a = a;
		this.depth = depth;
		this.stencil = stencil;
		this.samples = samples;
	}

	public void setTransparentFramebuffer (boolean transparent) {
		this.transparentFramebuffer = transparent;
	}

	public void setForegroundFPS (int fps) {
		this.foregroundFPS = fps;
	}

	public void setIdleFPS (int fps) {
		this.idleFPS = fps;
	}

	public void setPauseWhenMinimized (boolean pauseWhenMinimized) {
		this.pauseWhenMinimized = pauseWhenMinimized;
	}

	public void setPauseWhenLostFocus (boolean pauseWhenLostFocus) {
		this.pauseWhenLostFocus = pauseWhenLostFocus;
	}

	public void setPreferencesConfig (String directory, FileType fileType) {
		this.preferencesDirectory = directory;
		this.preferencesFileType = fileType;
	}

	public void setHdpiMode (HdpiMode mode) {
		this.hdpiMode = mode;
	}

	/** Enables debug output about the GL context and the SDL version in use. */
	public void enableDebug (boolean enable) {
		this.debug = enable;
	}

	public void setDebugStream (PrintStream stream) {
		this.debugStream = stream;
	}

	Sdl3ApplicationConfiguration copy () {
		Sdl3ApplicationConfiguration c = new Sdl3ApplicationConfiguration();
		c.title = title;
		c.width = width;
		c.height = height;
		c.applicationType = applicationType;
		c.version = version;
		c.disableAudio = disableAudio;
		c.audioDeviceSimultaneousSources = audioDeviceSimultaneousSources;
		c.audioDeviceBufferSize = audioDeviceBufferSize;
		c.audioDeviceBufferCount = audioDeviceBufferCount;
		c.maxNetThreads = maxNetThreads;
		c.glEmulation = glEmulation;
		c.gles30ContextMajorVersion = gles30ContextMajorVersion;
		c.gles30ContextMinorVersion = gles30ContextMinorVersion;
		c.r = r;
		c.g = g;
		c.b = b;
		c.a = a;
		c.depth = depth;
		c.stencil = stencil;
		c.samples = samples;
		c.transparentFramebuffer = transparentFramebuffer;
		c.vSyncEnabled = vSyncEnabled;
		c.idleFPS = idleFPS;
		c.foregroundFPS = foregroundFPS;
		c.pauseWhenMinimized = pauseWhenMinimized;
		c.pauseWhenLostFocus = pauseWhenLostFocus;
		c.resizable = resizable;
		c.decorated = decorated;
		c.initialVisible = initialVisible;
		c.fullscreen = fullscreen;
		c.preferencesDirectory = preferencesDirectory;
		c.preferencesFileType = preferencesFileType;
		c.hdpiMode = hdpiMode;
		c.debug = debug;
		c.debugStream = debugStream;
		return c;
	}
}