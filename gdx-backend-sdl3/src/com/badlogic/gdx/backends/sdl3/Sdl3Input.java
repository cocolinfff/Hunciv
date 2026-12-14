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
import static org.lwjgl.sdl.SDLKeycode.*;
import static org.lwjgl.sdl.SDLKeyboard.SDL_StartTextInput;
import static org.lwjgl.sdl.SDLMouse.*;

import org.lwjgl.sdl.SDL_Event;
import org.lwjgl.sdl.SDL_KeyboardEvent;
import org.lwjgl.sdl.SDL_MouseButtonEvent;
import org.lwjgl.sdl.SDL_MouseMotionEvent;
import org.lwjgl.sdl.SDL_MouseWheelEvent;

import com.badlogic.gdx.AbstractInput;
import com.badlogic.gdx.Input;
import com.badlogic.gdx.InputEventQueue;
import com.badlogic.gdx.InputProcessor;
import com.badlogic.gdx.graphics.glutils.HdpiMode;
import com.badlogic.gdx.input.NativeInputConfiguration;
import com.badlogic.gdx.utils.Disposable;

/** Derived from DefaultLwjgl3Input. GLFW pushes events through callbacks; SDL
 * hands them to whoever polls, so the five callback objects collapse into one
 * {@link #processEvent} that Sdl3Application calls from its event pump. */
public class Sdl3Input extends AbstractInput implements Disposable {
	private final Sdl3Application app;
	private InputProcessor inputProcessor;
	final InputEventQueue eventQueue = new InputEventQueue();

	int mouseX, mouseY;
	int mousePressed;
	int deltaX, deltaY;
	boolean justTouched;
	final boolean[] justPressedButtons = new boolean[5];
	char lastCharacter;

	public Sdl3Input (Sdl3Application app) {
		this.app = app;
		SDL_StartTextInput(app.getWindowHandle());
	}

	/** Feeds one polled SDL event into the gdx event queue. Window and quit
	 * events belong to Sdl3Application and are ignored here. */
	public void processEvent (SDL_Event event) {
		switch (event.type()) {
		case SDL_EVENT_KEY_DOWN:
		case SDL_EVENT_KEY_UP:
			keyEvent(event.key());
			break;
		case SDL_EVENT_TEXT_INPUT:
			textEvent(event.text().textString());
			break;
		case SDL_EVENT_MOUSE_MOTION:
			motionEvent(event.motion());
			break;
		case SDL_EVENT_MOUSE_BUTTON_DOWN:
		case SDL_EVENT_MOUSE_BUTTON_UP:
			buttonEvent(event.button());
			break;
		case SDL_EVENT_MOUSE_WHEEL:
			wheelEvent(event.wheel());
			break;
		}
	}

	private void keyEvent (SDL_KeyboardEvent key) {
		int gdxKey = getGdxKeyCode(key.key());
		if (key.down()) {
			if (key.repeat()) {
				if (lastCharacter != 0) {
					app.requestRendering();
					eventQueue.keyTyped(lastCharacter, System.nanoTime());
				}
				return;
			}
			eventQueue.keyDown(gdxKey, System.nanoTime());
			pressedKeyCount++;
			keyJustPressed = true;
			pressedKeys[gdxKey] = true;
			justPressedKeys[gdxKey] = true;
			app.requestRendering();
			lastCharacter = 0;
			// SDL drops control characters from TEXT_INPUT, so the editing keys
			// gdx expects to arrive as keyTyped have to be synthesised here.
			char character = characterForKeyCode(gdxKey);
			if (character != 0) {
				lastCharacter = character;
				eventQueue.keyTyped(character, System.nanoTime());
			}
		} else {
			pressedKeyCount = Math.max(0, pressedKeyCount - 1);
			pressedKeys[gdxKey] = false;
			app.requestRendering();
			eventQueue.keyUp(gdxKey, System.nanoTime());
		}
	}

	private void textEvent (String text) {
		if (text == null) return;
		app.requestRendering();
		long time = System.nanoTime();
		for (int i = 0; i < text.length(); i++) {
			char c = text.charAt(i);
			lastCharacter = c;
			eventQueue.keyTyped(c, time);
		}
	}

	private void motionEvent (SDL_MouseMotionEvent motion) {
		int x = (int)motion.x(), y = (int)motion.y();
		deltaX = x - mouseX;
		deltaY = y - mouseY;
		mouseX = x;
		mouseY = y;

		if (app.getConfig().hdpiMode == HdpiMode.Pixels) {
			float xScale = app.getGraphics().getBackBufferWidth() / (float)app.getGraphics().getLogicalWidth();
			float yScale = app.getGraphics().getBackBufferHeight() / (float)app.getGraphics().getLogicalHeight();
			deltaX = (int)(deltaX * xScale);
			deltaY = (int)(deltaY * yScale);
			mouseX = (int)(mouseX * xScale);
			mouseY = (int)(mouseY * yScale);
		}

		app.requestRendering();
		long time = System.nanoTime();
		if (mousePressed > 0) {
			eventQueue.touchDragged(mouseX, mouseY, 0, time);
		} else {
			eventQueue.mouseMoved(mouseX, mouseY, time);
		}
	}

	private void buttonEvent (SDL_MouseButtonEvent button) {
		int gdxButton = toGdxButton(button.button());
		if (gdxButton == -1) return;

		mouseX = (int)button.x();
		mouseY = (int)button.y();
		long time = System.nanoTime();
		app.requestRendering();
		if (button.down()) {
			mousePressed++;
			justTouched = true;
			justPressedButtons[gdxButton] = true;
			eventQueue.touchDown(mouseX, mouseY, 0, gdxButton, time);
		} else {
			mousePressed = Math.max(0, mousePressed - 1);
			eventQueue.touchUp(mouseX, mouseY, 0, gdxButton, time);
		}
	}

	private void wheelEvent (SDL_MouseWheelEvent wheel) {
		app.requestRendering();
		// SDL scrolls are positive away from the user; gdx wants the opposite.
		float x = wheel.x(), y = wheel.y();
		if (wheel.direction() == SDL_MOUSEWHEEL_FLIPPED) {
			x = -x;
			y = -y;
		}
		eventQueue.scrolled(-x, -y, System.nanoTime());
	}

	private static int toGdxButton (int sdlButton) {
		switch (sdlButton) {
		case SDL_BUTTON_LEFT:
			return Buttons.LEFT;
		case SDL_BUTTON_RIGHT:
			return Buttons.RIGHT;
		case SDL_BUTTON_MIDDLE:
			return Buttons.MIDDLE;
		case SDL_BUTTON_X1:
			return Buttons.BACK;
		case SDL_BUTTON_X2:
			return Buttons.FORWARD;
		default:
			return -1;
		}
	}

	private static int toSdlMask (int gdxButton) {
		switch (gdxButton) {
		case Buttons.LEFT:
			return SDL_BUTTON_LMASK;
		case Buttons.RIGHT:
			return SDL_BUTTON_RMASK;
		case Buttons.MIDDLE:
			return SDL_BUTTON_MMASK;
		case Buttons.BACK:
			return SDL_BUTTON_X1MASK;
		case Buttons.FORWARD:
			return SDL_BUTTON_X2MASK;
		default:
			return 0;
		}
	}

	public void resetPollingStates () {
		justTouched = false;
		keyJustPressed = false;
		for (int i = 0; i < justPressedKeys.length; i++)
			justPressedKeys[i] = false;
		for (int i = 0; i < justPressedButtons.length; i++)
			justPressedButtons[i] = false;
		eventQueue.drain(null);
	}

	public void update () {
		eventQueue.drain(inputProcessor);
	}

	public void prepareNext () {
		if (justTouched) {
			justTouched = false;
			for (int i = 0; i < justPressedButtons.length; i++)
				justPressedButtons[i] = false;
		}
		if (keyJustPressed) {
			keyJustPressed = false;
			for (int i = 0; i < justPressedKeys.length; i++)
				justPressedKeys[i] = false;
		}
		deltaX = 0;
		deltaY = 0;
	}

	@Override
	public int getMaxPointers () {
		return 1;
	}

	@Override
	public int getX () {
		return mouseX;
	}

	@Override
	public int getX (int pointer) {
		return pointer == 0 ? mouseX : 0;
	}

	@Override
	public int getDeltaX () {
		return deltaX;
	}

	@Override
	public int getDeltaX (int pointer) {
		return pointer == 0 ? deltaX : 0;
	}

	@Override
	public int getY () {
		return mouseY;
	}

	@Override
	public int getY (int pointer) {
		return pointer == 0 ? mouseY : 0;
	}

	@Override
	public int getDeltaY () {
		return deltaY;
	}

	@Override
	public int getDeltaY (int pointer) {
		return pointer == 0 ? deltaY : 0;
	}

	@Override
	public boolean isTouched () {
		return SDL_GetMouseState(null, null) != 0;
	}

	@Override
	public boolean justTouched () {
		return justTouched;
	}

	@Override
	public boolean isTouched (int pointer) {
		return pointer == 0 && isTouched();
	}

	@Override
	public float getPressure () {
		return getPressure(0);
	}

	@Override
	public float getPressure (int pointer) {
		return isTouched(pointer) ? 1 : 0;
	}

	@Override
	public boolean isButtonPressed (int button) {
		int mask = toSdlMask(button);
		return mask != 0 && (SDL_GetMouseState(null, null) & mask) != 0;
	}

	@Override
	public boolean isButtonJustPressed (int button) {
		if (button < 0 || button >= justPressedButtons.length) return false;
		return justPressedButtons[button];
	}

	@Override
	public void getTextInput (TextInputListener listener, String title, String text, String hint) {
		getTextInput(listener, title, text, hint, OnscreenKeyboardType.Default);
	}

	@Override
	public void getTextInput (TextInputListener listener, String title, String text, String hint, OnscreenKeyboardType type) {
		listener.canceled();
	}

	@Override
	public long getCurrentEventTime () {
		return eventQueue.getCurrentEventTime();
	}

	@Override
	public void setInputProcessor (InputProcessor processor) {
		this.inputProcessor = processor;
	}

	@Override
	public InputProcessor getInputProcessor () {
		return inputProcessor;
	}

	@Override
	public void setCursorCatched (boolean catched) {
		SDL_SetWindowRelativeMouseMode(app.getWindowHandle(), catched);
	}

	@Override
	public boolean isCursorCatched () {
		return SDL_GetWindowRelativeMouseMode(app.getWindowHandle());
	}

	@Override
	public void setCursorPosition (int x, int y) {
		if (app.getConfig().hdpiMode == HdpiMode.Pixels) {
			float xScale = app.getGraphics().getLogicalWidth() / (float)app.getGraphics().getBackBufferWidth();
			float yScale = app.getGraphics().getLogicalHeight() / (float)app.getGraphics().getBackBufferHeight();
			x = (int)(x * xScale);
			y = (int)(y * yScale);
		}
		SDL_WarpMouseInWindow(app.getWindowHandle(), x, y);
		mouseX = x;
		mouseY = y;
	}

	protected char characterForKeyCode (int key) {
		switch (key) {
		case Keys.BACKSPACE:
			return 8;
		case Keys.TAB:
			return '\t';
		case Keys.FORWARD_DEL:
			return 127;
		case Keys.NUMPAD_ENTER:
		case Keys.ENTER:
			return '\n';
		}
		return 0;
	}

	public static int getGdxKeyCode (int sdlKeyCode) {
		switch (sdlKeyCode) {
		case SDLK_SPACE:
			return Input.Keys.SPACE;
		case SDLK_APOSTROPHE:
			return Input.Keys.APOSTROPHE;
		case SDLK_COMMA:
			return Input.Keys.COMMA;
		case SDLK_MINUS:
			return Input.Keys.MINUS;
		case SDLK_PERIOD:
			return Input.Keys.PERIOD;
		case SDLK_SLASH:
			return Input.Keys.SLASH;
		case SDLK_0:
			return Input.Keys.NUM_0;
		case SDLK_1:
			return Input.Keys.NUM_1;
		case SDLK_2:
			return Input.Keys.NUM_2;
		case SDLK_3:
			return Input.Keys.NUM_3;
		case SDLK_4:
			return Input.Keys.NUM_4;
		case SDLK_5:
			return Input.Keys.NUM_5;
		case SDLK_6:
			return Input.Keys.NUM_6;
		case SDLK_7:
			return Input.Keys.NUM_7;
		case SDLK_8:
			return Input.Keys.NUM_8;
		case SDLK_9:
			return Input.Keys.NUM_9;
		case SDLK_SEMICOLON:
			return Input.Keys.SEMICOLON;
		case SDLK_EQUALS:
			return Input.Keys.EQUALS;
		case SDLK_A:
			return Input.Keys.A;
		case SDLK_B:
			return Input.Keys.B;
		case SDLK_C:
			return Input.Keys.C;
		case SDLK_D:
			return Input.Keys.D;
		case SDLK_E:
			return Input.Keys.E;
		case SDLK_F:
			return Input.Keys.F;
		case SDLK_G:
			return Input.Keys.G;
		case SDLK_H:
			return Input.Keys.H;
		case SDLK_I:
			return Input.Keys.I;
		case SDLK_J:
			return Input.Keys.J;
		case SDLK_K:
			return Input.Keys.K;
		case SDLK_L:
			return Input.Keys.L;
		case SDLK_M:
			return Input.Keys.M;
		case SDLK_N:
			return Input.Keys.N;
		case SDLK_O:
			return Input.Keys.O;
		case SDLK_P:
			return Input.Keys.P;
		case SDLK_Q:
			return Input.Keys.Q;
		case SDLK_R:
			return Input.Keys.R;
		case SDLK_S:
			return Input.Keys.S;
		case SDLK_T:
			return Input.Keys.T;
		case SDLK_U:
			return Input.Keys.U;
		case SDLK_V:
			return Input.Keys.V;
		case SDLK_W:
			return Input.Keys.W;
		case SDLK_X:
			return Input.Keys.X;
		case SDLK_Y:
			return Input.Keys.Y;
		case SDLK_Z:
			return Input.Keys.Z;
		case SDLK_LEFTBRACKET:
			return Input.Keys.LEFT_BRACKET;
		case SDLK_BACKSLASH:
			return Input.Keys.BACKSLASH;
		case SDLK_RIGHTBRACKET:
			return Input.Keys.RIGHT_BRACKET;
		case SDLK_GRAVE:
			return Input.Keys.GRAVE;
		case SDLK_ESCAPE:
			return Input.Keys.ESCAPE;
		case SDLK_RETURN:
			return Input.Keys.ENTER;
		case SDLK_TAB:
			return Input.Keys.TAB;
		case SDLK_BACKSPACE:
			return Input.Keys.BACKSPACE;
		case SDLK_INSERT:
			return Input.Keys.INSERT;
		case SDLK_DELETE:
			return Input.Keys.FORWARD_DEL;
		case SDLK_RIGHT:
			return Input.Keys.RIGHT;
		case SDLK_LEFT:
			return Input.Keys.LEFT;
		case SDLK_DOWN:
			return Input.Keys.DOWN;
		case SDLK_UP:
			return Input.Keys.UP;
		case SDLK_PAGEUP:
			return Input.Keys.PAGE_UP;
		case SDLK_PAGEDOWN:
			return Input.Keys.PAGE_DOWN;
		case SDLK_HOME:
			return Input.Keys.HOME;
		case SDLK_END:
			return Input.Keys.END;
		case SDLK_CAPSLOCK:
			return Keys.CAPS_LOCK;
		case SDLK_SCROLLLOCK:
			return Keys.SCROLL_LOCK;
		case SDLK_PRINTSCREEN:
			return Keys.PRINT_SCREEN;
		case SDLK_PAUSE:
			return Keys.PAUSE;
		case SDLK_F1:
			return Input.Keys.F1;
		case SDLK_F2:
			return Input.Keys.F2;
		case SDLK_F3:
			return Input.Keys.F3;
		case SDLK_F4:
			return Input.Keys.F4;
		case SDLK_F5:
			return Input.Keys.F5;
		case SDLK_F6:
			return Input.Keys.F6;
		case SDLK_F7:
			return Input.Keys.F7;
		case SDLK_F8:
			return Input.Keys.F8;
		case SDLK_F9:
			return Input.Keys.F9;
		case SDLK_F10:
			return Input.Keys.F10;
		case SDLK_F11:
			return Input.Keys.F11;
		case SDLK_F12:
			return Input.Keys.F12;
		case SDLK_F13:
			return Input.Keys.F13;
		case SDLK_F14:
			return Input.Keys.F14;
		case SDLK_F15:
			return Input.Keys.F15;
		case SDLK_F16:
			return Input.Keys.F16;
		case SDLK_F17:
			return Input.Keys.F17;
		case SDLK_F18:
			return Input.Keys.F18;
		case SDLK_F19:
			return Input.Keys.F19;
		case SDLK_F20:
			return Input.Keys.F20;
		case SDLK_F21:
			return Input.Keys.F21;
		case SDLK_F22:
			return Input.Keys.F22;
		case SDLK_F23:
			return Input.Keys.F23;
		case SDLK_F24:
			return Input.Keys.F24;
		case SDLK_NUMLOCKCLEAR:
			return Keys.NUM_LOCK;
		case SDLK_KP_0:
			return Input.Keys.NUMPAD_0;
		case SDLK_KP_1:
			return Input.Keys.NUMPAD_1;
		case SDLK_KP_2:
			return Input.Keys.NUMPAD_2;
		case SDLK_KP_3:
			return Input.Keys.NUMPAD_3;
		case SDLK_KP_4:
			return Input.Keys.NUMPAD_4;
		case SDLK_KP_5:
			return Input.Keys.NUMPAD_5;
		case SDLK_KP_6:
			return Input.Keys.NUMPAD_6;
		case SDLK_KP_7:
			return Input.Keys.NUMPAD_7;
		case SDLK_KP_8:
			return Input.Keys.NUMPAD_8;
		case SDLK_KP_9:
			return Input.Keys.NUMPAD_9;
		case SDLK_KP_PERIOD:
			return Keys.NUMPAD_DOT;
		case SDLK_KP_DIVIDE:
			return Keys.NUMPAD_DIVIDE;
		case SDLK_KP_MULTIPLY:
			return Keys.NUMPAD_MULTIPLY;
		case SDLK_KP_MINUS:
			return Keys.NUMPAD_SUBTRACT;
		case SDLK_KP_PLUS:
			return Keys.NUMPAD_ADD;
		case SDLK_KP_ENTER:
			return Keys.NUMPAD_ENTER;
		case SDLK_KP_EQUALS:
			return Keys.NUMPAD_EQUALS;
		case SDLK_LSHIFT:
			return Input.Keys.SHIFT_LEFT;
		case SDLK_LCTRL:
			return Input.Keys.CONTROL_LEFT;
		case SDLK_LALT:
			return Input.Keys.ALT_LEFT;
		case SDLK_LGUI:
			return Input.Keys.SYM;
		case SDLK_RSHIFT:
			return Input.Keys.SHIFT_RIGHT;
		case SDLK_RCTRL:
			return Input.Keys.CONTROL_RIGHT;
		case SDLK_RALT:
			return Input.Keys.ALT_RIGHT;
		case SDLK_RGUI:
			return Input.Keys.SYM;
		case SDLK_MENU:
		case SDLK_APPLICATION:
			return Input.Keys.MENU;
		default:
			return Input.Keys.UNKNOWN;
		}
	}

	@Override
	public void dispose () {
	}

	// --------------------------------------------------------------------------
	// -------------------------- Nothing to see below this line except for stubs
	// --------------------------------------------------------------------------

	@Override
	public float getAccelerometerX () {
		return 0;
	}

	@Override
	public float getAccelerometerY () {
		return 0;
	}

	@Override
	public float getAccelerometerZ () {
		return 0;
	}

	@Override
	public boolean isPeripheralAvailable (Peripheral peripheral) {
		return peripheral == Peripheral.HardwareKeyboard;
	}

	@Override
	public int getRotation () {
		return 0;
	}

	@Override
	public Orientation getNativeOrientation () {
		return Orientation.Landscape;
	}

	@Override
	public void setOnscreenKeyboardVisible (boolean visible) {
	}

	@Override
	public void setOnscreenKeyboardVisible (boolean visible, OnscreenKeyboardType type) {
	}

	@Override
	public void openTextInputField (NativeInputConfiguration configuration) {
	}

	@Override
	public void closeTextInputField (boolean sendReturn) {
	}

	@Override
	public void setKeyboardHeightObserver (KeyboardHeightObserver observer) {
	}

	@Override
	public void vibrate (int milliseconds) {
	}

	@Override
	public void vibrate (int milliseconds, boolean fallback) {
	}

	@Override
	public void vibrate (int milliseconds, int amplitude, boolean fallback) {
	}

	@Override
	public void vibrate (VibrationType vibrationType) {
	}

	@Override
	public float getAzimuth () {
		return 0;
	}

	@Override
	public float getPitch () {
		return 0;
	}

	@Override
	public float getRoll () {
		return 0;
	}

	@Override
	public void getRotationMatrix (float[] matrix) {
	}

	@Override
	public float getGyroscopeX () {
		return 0;
	}

	@Override
	public float getGyroscopeY () {
		return 0;
	}

	@Override
	public float getGyroscopeZ () {
		return 0;
	}
}