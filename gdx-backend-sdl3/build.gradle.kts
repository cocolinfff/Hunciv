plugins {
    `java-library`
}

java {
    sourceCompatibility = JavaVersion.VERSION_1_8
    targetCompatibility = JavaVersion.VERSION_1_8
}

sourceSets {
    main {
        java.srcDir("src/")
    }
}

// lwjgl-sdl only exists from 3.4 onwards, so the whole backend sits on 3.4.3 even
// though gdx 1.14.2's own desktop backend pins 3.3.3. The org.lwjgl.opengl /
// org.lwjgl.openal / org.lwjgl.system APIs these classes use are unchanged between them.
val lwjglVersion = "3.4.3"

dependencies {
    api("com.badlogicgames.gdx:gdx:1.14.2")
    api("org.lwjgl:lwjgl:$lwjglVersion")
    api("org.lwjgl:lwjgl-opengl:$lwjglVersion")
    api("org.lwjgl:lwjgl-openal:$lwjglVersion")
    api("org.lwjgl:lwjgl-sdl:$lwjglVersion")
    implementation("org.lwjgl:lwjgl-stb:$lwjglVersion")
    implementation("com.badlogicgames.gdx:gdx-jnigen-loader:2.5.2")
    implementation("com.badlogicgames.jlayer:jlayer:1.0.1-gdx")
    implementation("org.jcraft:jorbis:0.0.17")
}