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

import static org.lwjgl.sdl.SDLMouse.*;
import static org.lwjgl.sdl.SDLPixels.SDL_PIXELFORMAT_RGBA32;
import static org.lwjgl.sdl.SDLSurface.SDL_CreateSurface;
import static org.lwjgl.sdl.SDLSurface.SDL_DestroySurface;

import java.nio.ByteBuffer;
import java.util.EnumMap;
import java.util.Map;

import org.lwjgl.sdl.SDL_Surface;

import com.badlogic.gdx.graphics.Cursor;
import com.badlogic.gdx.graphics.Pixmap;
import com.badlogic.gdx.utils.GdxRuntimeException;

/** Derived from Lwjgl3Cursor. SDL cursors are global rather than per-window, so
 * the window handle and the per-window dispose sweep are both gone. */
public class Sdl3Cursor implements Cursor {
	private static final Map<SystemCursor, Long> systemCursors = new EnumMap<>(SystemCursor.class);

	final long sdlCursor;

	Sdl3Cursor (Pixmap pixmap, int xHotspot, int yHotspot) {
		if (pixmap.getFormat() != Pixmap.Format.RGBA8888)
			throw new GdxRuntimeException("Cursor image pixmap is not in RGBA8888 format.");
		if (xHotspot < 0 || xHotspot >= pixmap.getWidth() || yHotspot < 0 || yHotspot >= pixmap.getHeight())
			throw new GdxRuntimeException("Cursor hotspot is outside the image bounds.");

		int width = pixmap.getWidth(), height = pixmap.getHeight();
		SDL_Surface surface = SDL_CreateSurface(width, height, SDL_PIXELFORMAT_RGBA32);
		if (surface == null) throw new GdxRuntimeException("SDL_CreateSurface failed");
		try {
			ByteBuffer src = pixmap.getPixels();
			ByteBuffer dst = surface.pixels();
			int rowBytes = width * 4;
			for (int y = 0; y < height; y++) {
				// Pixmap rows are tightly packed, SDL surface rows are pitch-aligned.
				src.limit((y + 1) * rowBytes).position(y * rowBytes);
				dst.position(y * surface.pitch());
				dst.put(src);
			}
			sdlCursor = SDL_CreateColorCursor(surface, xHotspot, yHotspot);
		} finally {
			SDL_DestroySurface(surface);
		}
		if (sdlCursor == 0) throw new GdxRuntimeException("SDL_CreateColorCursor failed");
	}

	static void setCursor (Sdl3Cursor cursor) {
		SDL_ShowCursor();
		SDL_SetCursor(cursor.sdlCursor);
	}

	static void setSystemCursor (SystemCursor systemCursor) {
		if (systemCursor == SystemCursor.None) {
			SDL_HideCursor();
			return;
		}
		SDL_ShowCursor();
		Long handle = systemCursors.get(systemCursor);
		if (handle == null) {
			long created = SDL_CreateSystemCursor(toSdl(systemCursor));
			if (created == 0) return;
			handle = created;
			systemCursors.put(systemCursor, handle);
		}
		SDL_SetCursor(handle);
	}

	static void disposeSystemCursors () {
		for (long handle : systemCursors.values())
			SDL_DestroyCursor(handle);
		systemCursors.clear();
	}

	private static int toSdl (SystemCursor c) {
		switch (c) {
		case Ibeam:
			return SDL_SYSTEM_CURSOR_TEXT;
		case Crosshair:
			return SDL_SYSTEM_CURSOR_CROSSHAIR;
		case Hand:
			return SDL_SYSTEM_CURSOR_POINTER;
		case HorizontalResize:
			return SDL_SYSTEM_CURSOR_EW_RESIZE;
		case VerticalResize:
			return SDL_SYSTEM_CURSOR_NS_RESIZE;
		case NWSEResize:
			return SDL_SYSTEM_CURSOR_NWSE_RESIZE;
		case NESWResize:
			return SDL_SYSTEM_CURSOR_NESW_RESIZE;
		case AllResize:
			return SDL_SYSTEM_CURSOR_MOVE;
		case NotAllowed:
			return SDL_SYSTEM_CURSOR_NOT_ALLOWED;
		default:
			return SDL_SYSTEM_CURSOR_DEFAULT;
		}
	}

	@Override
	public void dispose () {
		SDL_DestroyCursor(sdlCursor);
	}
}