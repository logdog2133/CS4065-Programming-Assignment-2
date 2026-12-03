JAVAC ?= javac
JAVA ?= java
PYTHON ?= python3
GSON_VERSION := 2.11.0
GSON := lib/gson-$(GSON_VERSION).jar
SOURCES := Client.java ServerConnection.java ResponseHandler.java

.PHONY: all run test clean
all: build/.compiled

$(GSON):
	mkdir -p lib
	curl --fail --location --retry 2 https://repo.maven.apache.org/maven2/com/google/code/gson/gson/$(GSON_VERSION)/gson-$(GSON_VERSION).jar --output $@.tmp
	mv $@.tmp $@

build/.compiled: $(SOURCES) $(GSON)
	mkdir -p build
	$(JAVAC) --release 17 -encoding UTF-8 -cp "$(GSON)" -d build $(SOURCES)
	touch $@

run: all
	$(JAVA) -Dfile.encoding=UTF-8 -cp "build:$(GSON)" Client

test: all
	$(PYTHON) -B -m unittest -v test_server test_client test_java_client

clean:
	rm -rf build
