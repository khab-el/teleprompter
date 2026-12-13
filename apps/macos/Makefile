# Builds with Command Line Tools; the full Xcode toolchain is not required.
export DEVELOPER_DIR ?= /Library/Developer/CommandLineTools
FW := $(DEVELOPER_DIR)/Library/Developer/Frameworks
TEST_FLAGS := -Xswiftc -F -Xswiftc $(FW) -Xlinker -F -Xlinker $(FW) -Xlinker -rpath -Xlinker $(FW) -Xlinker -rpath -Xlinker $(DEVELOPER_DIR)/Library/Developer/usr/lib

.PHONY: build test release app clean
build:
	swift build
test:
	swift test $(TEST_FLAGS)
release:
	swift build -c release
app: release
	../../scripts/build_app.sh
clean:
	swift package clean
