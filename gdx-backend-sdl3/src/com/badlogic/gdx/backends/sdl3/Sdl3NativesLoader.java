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

import com.badlogic.gdx.utils.GdxNativesLoader;

public final class Sdl3NativesLoader {

	/** The bootstrap already loaded libgdx, libgdx-freetype and libopenal from the
	 * bundle through a Java caller frame, and marked them loaded. Letting gdx's
	 * own loader run would extract a copy into java.io.tmpdir and System.load
	 * that -- the sandbox is writable but not executable, so it would fail.
	 *
	 * LWJGL is different: it binds libSDL3.so and libopenal.so by dlopen from its
	 * own Java code, so org.lwjgl.librarypath (set by the bootstrap, bundle lib
	 * dir first) is all it needs. */
	static public void load () {
		GdxNativesLoader.disableNativesLoading = true;
	}
}