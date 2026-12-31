#import "ParityRunner.h"

@interface PRDropView : NSView
@property (copy, nonatomic, nullable) void (^onDropPath)(NSString *path);
@end

@implementation PRDropView

- (instancetype)initWithFrame:(NSRect)frameRect {
    self = [super initWithFrame:frameRect];
    if (self) {
        [self registerForDraggedTypes:@[NSPasteboardTypeFileURL]];
    }
    return self;
}

- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender {
    (void)sender;
    return NSDragOperationCopy;
}

- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    NSPasteboard *pb = [sender draggingPasteboard];
    NSArray<NSURL *> *urls = [pb readObjectsForClasses:@[[NSURL class]]
                                               options:@{ NSPasteboardURLReadingFileURLsOnlyKey: @YES }];
    NSURL *first = urls.firstObject;
    if (first.path && self.onDropPath) {
        self.onDropPath(first.path);
        return YES;
    }
    return NO;
}

@end

@interface PRAppDelegate ()
@property (strong, nonatomic) NSMutableArray<PRCheckResult *> *results;
@property (strong, nonatomic) NSTextField *titleLabel;
@property (strong, nonatomic) NSTextField *subtitleLabel;
@property (strong, nonatomic) NSPopUpButton *languagePopup;
@property (strong, nonatomic) NSTextField *targetLabel;
@property (strong, nonatomic) NSTextField *targetPathLabel;
@property (strong, nonatomic) NSTextField *dropHintLabel;
@property (strong, nonatomic) NSButton *chooseTargetButton;
@property (strong, nonatomic) NSButton *clearTargetButton;
@property (strong, nonatomic) NSButton *quarantineCheckbox;
@property (strong, nonatomic) NSButton *runButton;
@property (strong, nonatomic) NSButton *jsonCopyButton;
@property (strong, nonatomic) NSButton *exportButton;
@property (copy, nonatomic, nullable) NSDictionary<NSString *, id> *cachedHostMetadata;
@property (assign, nonatomic) BOOL hasCompletedRun;
@property (strong, nonatomic) NSTextField *summaryLabel;
@property (strong, nonatomic) NSStackView *checksStack;
@property (strong, nonatomic) NSScrollView *checksScroll;
@property (strong, nonatomic) NSTextField *versionLabel;
@property (strong, nonatomic) NSTextField *updateStatusLabel;
@property (strong, nonatomic) NSButton *updateButton;
@property (assign, nonatomic) PRUpdateState updateState;
@property (strong, nonatomic, nullable) PRUpdateRelease *availableUpdate;
@property (copy, nonatomic, nullable) NSString *updateDetailText;
@property (strong, nonatomic) PRAppVersion *currentVersion;
@end

@implementation PRAppDelegate

- (instancetype)init {
    self = [super init];
    if (self) {
        _language = PRLanguageEnGB;
        _results = [[PRRunner defaultChecks] mutableCopy];
        _runQuarantineProbe = YES;
        _isRunning = NO;
        _hasCompletedRun = NO;
        _cachedHostMetadata = nil;
        _updateState = PRUpdateStateIdle;
        _currentVersion = [PRAppVersion currentBundleVersion];
    }
    return self;
}

- (void)buildMainMenu {
    NSMenu *menubar = [[NSMenu alloc] init];
    NSMenuItem *appMenuItem = [[NSMenuItem alloc] init];
    [menubar addItem:appMenuItem];
    [NSApp setMainMenu:menubar];

    NSMenu *appMenu = [[NSMenu alloc] init];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.run" language:self.language]
                       action:@selector(runAllChecks:)
                keyEquivalent:@"r"];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.export" language:self.language]
                       action:@selector(exportReports:)
                keyEquivalent:@"e"];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.check_updates" language:self.language]
                       action:@selector(updateButtonClicked:)
                keyEquivalent:@"u"];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:[PRLocalizer text:@"menu.quit" language:self.language]
                       action:@selector(terminate:)
                keyEquivalent:@"q"];
    [appMenuItem setSubmenu:appMenu];
}

- (NSColor *)colorForStatus:(PRCheckStatus)status {
    switch (status) {
        case PRCheckStatusPass: return [NSColor systemGreenColor];
        case PRCheckStatusNeedsHardware:
            return [NSColor colorWithName:nil dynamicProvider:^NSColor *(NSAppearance *appearance) {
                NSAppearanceName match = [appearance bestMatchFromAppearancesWithNames:@[NSAppearanceNameDarkAqua, NSAppearanceNameAqua]];
                if ([match isEqualToString:NSAppearanceNameDarkAqua]) {
                    return [NSColor colorWithSRGBRed:0.99 green:0.88 blue:0.28 alpha:1.0];
                }
                return [NSColor colorWithSRGBRed:0.70 green:0.49 blue:0.00 alpha:1.0];
            }];
        case PRCheckStatusPartial: return [NSColor systemYellowColor];
        case PRCheckStatusWarn: return [NSColor systemOrangeColor];
        case PRCheckStatusFail: return [NSColor systemRedColor];
        case PRCheckStatusRunning: return [NSColor systemBlueColor];
        case PRCheckStatusSkipped: return [NSColor secondaryLabelColor];
        case PRCheckStatusPending: return [NSColor tertiaryLabelColor];
    }
    return [NSColor secondaryLabelColor];
}

- (void)setupLanguagePopup {
    [self.languagePopup removeAllItems];
    NSArray<NSNumber *> *langs = @[@(PRLanguageEnGB), @(PRLanguageTh)];
    for (NSNumber *num in langs) {
        PRLanguage lang = (PRLanguage)num.integerValue;
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:[PRLocalizer displayNameForLanguage:lang]
                                                      action:nil
                                               keyEquivalent:@""];
        item.tag = (NSInteger)lang;
        item.image = [PRLocalizer flagImageForLanguage:lang size:NSMakeSize(20, 14)];
        [self.languagePopup.menu addItem:item];
    }
    [self.languagePopup selectItemWithTag:(NSInteger)self.language];
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    [self buildMainMenu];

    NSRect frame = NSMakeRect(0, 0, 860, 680);
    NSWindowStyleMask style = NSWindowStyleMaskTitled |
                              NSWindowStyleMaskClosable |
                              NSWindowStyleMaskMiniaturizable |
                              NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:frame
                                              styleMask:style
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.minSize = NSMakeSize(720, 560);
    self.window.title = [PRLocalizer text:@"app.title" language:self.language];

    __weak typeof(self) weakSelf = self;
    PRDropView *root = [[PRDropView alloc] initWithFrame:frame];
    root.onDropPath = ^(NSString *path) {
        weakSelf.targetPath = path;
        [weakSelf applyLocalization];
    };
    self.window.contentView = root;

    NSStackView *mainStack = [NSStackView stackViewWithViews:@[]];
    mainStack.orientation = NSUserInterfaceLayoutOrientationVertical;
    mainStack.alignment = NSLayoutAttributeLeading;
    mainStack.spacing = 12;
    mainStack.edgeInsets = NSEdgeInsetsMake(20, 22, 18, 22);
    mainStack.translatesAutoresizingMaskIntoConstraints = NO;
    [root addSubview:mainStack];
    [NSLayoutConstraint activateConstraints:@[
        [mainStack.topAnchor constraintEqualToAnchor:root.topAnchor],
        [mainStack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor],
        [mainStack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor],
        [mainStack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor],
    ]];

    // Header row with title + country-flag dropdown language selector.
    NSStackView *headerRow = [NSStackView stackViewWithViews:@[]];
    headerRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    headerRow.alignment = NSLayoutAttributeTop;
    headerRow.spacing = 12;

    NSStackView *titleStack = [NSStackView stackViewWithViews:@[]];
    titleStack.orientation = NSUserInterfaceLayoutOrientationVertical;
    titleStack.alignment = NSLayoutAttributeLeading;
    titleStack.spacing = 4;

    self.titleLabel = [NSTextField labelWithString:@""];
    self.titleLabel.font = [NSFont boldSystemFontOfSize:20.0];
    self.subtitleLabel = [NSTextField wrappingLabelWithString:@""];
    self.subtitleLabel.font = [NSFont systemFontOfSize:13.0];
    self.subtitleLabel.textColor = [NSColor secondaryLabelColor];
    [titleStack addArrangedSubview:self.titleLabel];
    [titleStack addArrangedSubview:self.subtitleLabel];

    self.languagePopup = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    self.languagePopup.target = self;
    self.languagePopup.action = @selector(languageChanged:);
    [self setupLanguagePopup];
    [self.languagePopup setContentHuggingPriority:NSLayoutPriorityRequired
                                   forOrientation:NSLayoutConstraintOrientationHorizontal];

    [headerRow addArrangedSubview:titleStack];
    [headerRow addArrangedSubview:self.languagePopup];
    [mainStack addArrangedSubview:headerRow];
    [headerRow.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    // Target selector card.
    NSBox *targetBox = [[NSBox alloc] init];
    targetBox.boxType = NSBoxCustom;
    targetBox.cornerRadius = 8.0;
    targetBox.borderColor = [NSColor separatorColor];
    targetBox.borderWidth = 1.0;
    targetBox.fillColor = [NSColor controlBackgroundColor];
    targetBox.translatesAutoresizingMaskIntoConstraints = NO;

    NSStackView *targetInner = [NSStackView stackViewWithViews:@[]];
    targetInner.orientation = NSUserInterfaceLayoutOrientationVertical;
    targetInner.alignment = NSLayoutAttributeLeading;
    targetInner.spacing = 6;
    targetInner.edgeInsets = NSEdgeInsetsMake(10, 12, 10, 12);
    targetInner.translatesAutoresizingMaskIntoConstraints = NO;
    [targetBox addSubview:targetInner];
    [NSLayoutConstraint activateConstraints:@[
        [targetInner.topAnchor constraintEqualToAnchor:targetBox.topAnchor],
        [targetInner.bottomAnchor constraintEqualToAnchor:targetBox.bottomAnchor],
        [targetInner.leadingAnchor constraintEqualToAnchor:targetBox.leadingAnchor],
        [targetInner.trailingAnchor constraintEqualToAnchor:targetBox.trailingAnchor],
    ]];

    NSStackView *targetRow = [NSStackView stackViewWithViews:@[]];
    targetRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    targetRow.spacing = 8;
    self.targetLabel = [NSTextField labelWithString:@""];
    self.targetLabel.font = [NSFont boldSystemFontOfSize:12.5];
    self.targetPathLabel = [NSTextField labelWithString:@""];
    self.targetPathLabel.lineBreakMode = NSLineBreakByTruncatingMiddle;
    self.targetPathLabel.textColor = [NSColor secondaryLabelColor];
    self.chooseTargetButton = [NSButton buttonWithTitle:@"" target:self action:@selector(chooseTarget:)];
    self.clearTargetButton = [NSButton buttonWithTitle:@"" target:self action:@selector(clearTarget:)];
    [targetRow addArrangedSubview:self.targetLabel];
    [targetRow addArrangedSubview:self.targetPathLabel];
    [targetRow addArrangedSubview:self.chooseTargetButton];
    [targetRow addArrangedSubview:self.clearTargetButton];
    [targetInner addArrangedSubview:targetRow];
    [targetRow.widthAnchor constraintEqualToAnchor:targetInner.widthAnchor constant:-24].active = YES;

    self.dropHintLabel = [NSTextField wrappingLabelWithString:@""];
    self.dropHintLabel.font = [NSFont systemFontOfSize:11.5];
    self.dropHintLabel.textColor = [NSColor tertiaryLabelColor];
    [targetInner addArrangedSubview:self.dropHintLabel];

    self.quarantineCheckbox = [NSButton checkboxWithTitle:@"" target:self action:@selector(quarantineToggled:)];
    self.quarantineCheckbox.state = self.runQuarantineProbe ? NSControlStateValueOn : NSControlStateValueOff;
    [targetInner addArrangedSubview:self.quarantineCheckbox];

    [mainStack addArrangedSubview:targetBox];
    [targetBox.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    // Action bar.
    NSStackView *actionRow = [NSStackView stackViewWithViews:@[]];
    actionRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    actionRow.spacing = 10;
    self.runButton = [NSButton buttonWithTitle:@"" target:self action:@selector(runAllChecks:)];
    self.runButton.bezelStyle = NSBezelStyleRounded;
    self.runButton.keyEquivalent = @"\r";
    self.jsonCopyButton = [NSButton buttonWithTitle:@"" target:self action:@selector(copyReportJSON:)];
    self.exportButton = [NSButton buttonWithTitle:@"" target:self action:@selector(exportReports:)];
    self.summaryLabel = [NSTextField wrappingLabelWithString:@""];
    self.summaryLabel.font = [NSFont systemFontOfSize:12.5];
    self.summaryLabel.textColor = [NSColor secondaryLabelColor];
    [actionRow addArrangedSubview:self.runButton];
    [actionRow addArrangedSubview:self.jsonCopyButton];
    [actionRow addArrangedSubview:self.exportButton];
    [actionRow addArrangedSubview:self.summaryLabel];
    [mainStack addArrangedSubview:actionRow];
    [actionRow.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    // Scrollable check cards.
    self.checksScroll = [[NSScrollView alloc] init];
    self.checksScroll.hasVerticalScroller = YES;
    self.checksScroll.borderType = NSBezelBorder;
    self.checksScroll.translatesAutoresizingMaskIntoConstraints = NO;

    self.checksStack = [NSStackView stackViewWithViews:@[]];
    self.checksStack.orientation = NSUserInterfaceLayoutOrientationVertical;
    self.checksStack.alignment = NSLayoutAttributeLeading;
    self.checksStack.spacing = 8;
    self.checksStack.edgeInsets = NSEdgeInsetsMake(10, 10, 10, 10);
    self.checksStack.translatesAutoresizingMaskIntoConstraints = NO;

    NSView *docView = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 800, 420)];
    docView.translatesAutoresizingMaskIntoConstraints = NO;
    [docView addSubview:self.checksStack];
    self.checksScroll.documentView = docView;

    [NSLayoutConstraint activateConstraints:@[
        [self.checksStack.topAnchor constraintEqualToAnchor:docView.topAnchor],
        [self.checksStack.bottomAnchor constraintEqualToAnchor:docView.bottomAnchor],
        [self.checksStack.leadingAnchor constraintEqualToAnchor:docView.leadingAnchor],
        [self.checksStack.trailingAnchor constraintEqualToAnchor:docView.trailingAnchor],
        [docView.widthAnchor constraintEqualToAnchor:self.checksScroll.contentView.widthAnchor],
    ]];

    [mainStack addArrangedSubview:self.checksScroll];
    [self.checksScroll.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;
    [self.checksScroll.heightAnchor constraintGreaterThanOrEqualToConstant:300].active = YES;

    // Footer row with dynamic Bundle.main version and self-update controls.
    NSStackView *footerRow = [NSStackView stackViewWithViews:@[]];
    footerRow.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    footerRow.alignment = NSLayoutAttributeCenterY;
    footerRow.spacing = 10;

    self.versionLabel = [NSTextField labelWithString:@""];
    self.versionLabel.font = [NSFont monospacedSystemFontOfSize:11.0 weight:NSFontWeightRegular];
    self.versionLabel.textColor = [NSColor secondaryLabelColor];
    [self.versionLabel setContentHuggingPriority:NSLayoutPriorityRequired
                                  forOrientation:NSLayoutConstraintOrientationHorizontal];

    self.updateStatusLabel = [NSTextField labelWithString:@""];
    self.updateStatusLabel.font = [NSFont systemFontOfSize:11.5];
    self.updateStatusLabel.textColor = [NSColor secondaryLabelColor];
    self.updateStatusLabel.lineBreakMode = NSLineBreakByTruncatingTail;

    self.updateButton = [NSButton buttonWithTitle:@"" target:self action:@selector(updateButtonClicked:)];
    self.updateButton.bezelStyle = NSBezelStyleRounded;
    [self.updateButton setContentHuggingPriority:NSLayoutPriorityRequired
                                  forOrientation:NSLayoutConstraintOrientationHorizontal];

    [footerRow addArrangedSubview:self.versionLabel];
    [footerRow addArrangedSubview:self.updateStatusLabel];
    [footerRow addArrangedSubview:self.updateButton];
    [mainStack addArrangedSubview:footerRow];
    [footerRow.widthAnchor constraintEqualToAnchor:mainStack.widthAnchor constant:-44].active = YES;

    [self applyLocalization];
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
}

- (void)applyLocalization {
    self.window.title = [PRLocalizer text:@"app.title" language:self.language];
    self.titleLabel.stringValue = [PRLocalizer text:@"app.title" language:self.language];
    self.subtitleLabel.stringValue = [PRLocalizer text:@"app.subtitle" language:self.language];
    self.targetLabel.stringValue = [PRLocalizer text:@"target.title" language:self.language];
    self.targetPathLabel.stringValue = self.targetPath.length > 0
        ? self.targetPath
        : [PRLocalizer text:@"target.self" language:self.language];
    self.dropHintLabel.stringValue = [PRLocalizer text:@"target.drop_hint" language:self.language];
    self.chooseTargetButton.title = [PRLocalizer text:@"target.choose" language:self.language];
    self.clearTargetButton.title = [PRLocalizer text:@"target.clear" language:self.language];
    self.clearTargetButton.enabled = (self.targetPath.length > 0);
    self.quarantineCheckbox.title = [PRLocalizer text:@"options.quarantine" language:self.language];
    self.runButton.title = self.isRunning
        ? [PRLocalizer text:@"button.running" language:self.language]
        : [PRLocalizer text:@"button.run_all" language:self.language];
    self.runButton.enabled = !self.isRunning;
    self.jsonCopyButton.title = [PRLocalizer text:@"button.copy_json" language:self.language];
    self.jsonCopyButton.enabled = (self.hasCompletedRun && !self.isRunning);
    self.exportButton.title = [PRLocalizer text:@"button.export" language:self.language];
    self.exportButton.enabled = (self.hasCompletedRun && !self.isRunning);
    [self updateFooterLocalization];
    [self updateSummaryLabel];
    [self rebuildChecksUI];
    [self buildMainMenu];
}

- (void)updateFooterLocalization {
    NSString *verFmt = [PRLocalizer text:@"update.version_format" language:self.language];
    self.versionLabel.stringValue = [NSString stringWithFormat:verFmt, [self.currentVersion displayString]];

    switch (self.updateState) {
        case PRUpdateStateIdle:
            self.updateStatusLabel.stringValue = @"";
            self.updateButton.title = [PRLocalizer text:@"update.check" language:self.language];
            self.updateButton.enabled = YES;
            break;
        case PRUpdateStateChecking:
            self.updateStatusLabel.stringValue = [PRLocalizer text:@"update.checking" language:self.language];
            self.updateButton.title = [PRLocalizer text:@"update.checking" language:self.language];
            self.updateButton.enabled = NO;
            break;
        case PRUpdateStateUpToDate: {
            NSString *fmt = [PRLocalizer text:@"update.up_to_date" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:fmt, [self.currentVersion displayString]];
            self.updateButton.title = [PRLocalizer text:@"update.check" language:self.language];
            self.updateButton.enabled = YES;
            break;
        }
        case PRUpdateStateUpdateAvailable: {
            NSString *newVer = self.availableUpdate ? [self.availableUpdate.version displayString] : @"";
            NSString *statusFmt = [PRLocalizer text:@"update.available" language:self.language];
            NSString *btnFmt = [PRLocalizer text:@"update.install" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:statusFmt, newVer];
            self.updateButton.title = [NSString stringWithFormat:btnFmt, newVer];
            self.updateButton.enabled = YES;
            break;
        }
        case PRUpdateStateDownloading: {
            NSString *fmt = [PRLocalizer text:@"update.downloading" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:fmt, self.updateDetailText ?: @""];
            self.updateButton.title = [PRLocalizer text:@"update.installing" language:self.language];
            self.updateButton.enabled = NO;
            break;
        }
        case PRUpdateStateInstalling:
            self.updateStatusLabel.stringValue = [PRLocalizer text:@"update.installing" language:self.language];
            self.updateButton.title = [PRLocalizer text:@"update.installing" language:self.language];
            self.updateButton.enabled = NO;
            break;
        case PRUpdateStateError: {
            NSString *fmt = [PRLocalizer text:@"update.error" language:self.language];
            self.updateStatusLabel.stringValue = [NSString stringWithFormat:fmt, self.updateDetailText ?: @"unknown"];
            self.updateButton.title = [PRLocalizer text:@"update.check" language:self.language];
            self.updateButton.enabled = YES;
            break;
        }
    }
}

- (void)updateButtonClicked:(id)sender {
    (void)sender;
    if (self.updateState == PRUpdateStateChecking ||
        self.updateState == PRUpdateStateDownloading ||
        self.updateState == PRUpdateStateInstalling) {
        return;
    }

    if (self.updateState == PRUpdateStateUpdateAvailable && self.availableUpdate != nil) {
        self.updateState = PRUpdateStateDownloading;
        self.updateDetailText = self.availableUpdate.zipDownloadURL.lastPathComponent ?: @"";
        [self updateFooterLocalization];

        [PRUpdateChecker downloadVerifyAndInstallRelease:self.availableUpdate
                                                progress:^(PRUpdateState state, NSString *detail) {
            self.updateState = state;
            self.updateDetailText = detail;
            [self updateFooterLocalization];
        } completion:^(BOOL success, NSError *error) {
            if (!success) {
                self.updateState = PRUpdateStateError;
                self.updateDetailText = error.localizedDescription ?: @"unknown";
                [self updateFooterLocalization];
            }
        }];
        return;
    }

    self.updateState = PRUpdateStateChecking;
    self.updateDetailText = nil;
    self.availableUpdate = nil;
    [self updateFooterLocalization];

    [PRUpdateChecker checkForUpdatesWithCurrentVersion:self.currentVersion
                                            completion:^(PRUpdateRelease *release, NSError *error) {
        if (error) {
            self.updateState = PRUpdateStateError;
            self.updateDetailText = error.localizedDescription ?: @"unknown";
        } else if (release) {
            self.availableUpdate = release;
            self.updateState = PRUpdateStateUpdateAvailable;
        } else {
            self.updateState = PRUpdateStateUpToDate;
        }
        [self updateFooterLocalization];
    }];
}

- (void)updateSummaryLabel {
    if (self.isRunning) {
        self.summaryLabel.stringValue = [PRLocalizer text:@"summary.running" language:self.language];
        return;
    }
    NSUInteger passCount = 0, needsHwCount = 0, partialCount = 0, warnCount = 0, failCount = 0, skipCount = 0;
    for (PRCheckResult *r in self.results) {
        if (r.status == PRCheckStatusPass) passCount++;
        else if (r.status == PRCheckStatusNeedsHardware) needsHwCount++;
        else if (r.status == PRCheckStatusPartial) partialCount++;
        else if (r.status == PRCheckStatusWarn) warnCount++;
        else if (r.status == PRCheckStatusFail) failCount++;
        else if (r.status == PRCheckStatusSkipped) skipCount++;
    }
    if (passCount + needsHwCount + partialCount + warnCount + failCount + skipCount == 0) {
        self.summaryLabel.stringValue = [PRLocalizer text:@"summary.idle" language:self.language];
    } else {
        NSString *fmt = [PRLocalizer text:@"summary.format" language:self.language];
        self.summaryLabel.stringValue = [NSString stringWithFormat:fmt,
                                         (unsigned long)passCount,
                                         (unsigned long)needsHwCount,
                                         (unsigned long)partialCount,
                                         (unsigned long)warnCount,
                                         (unsigned long)failCount,
                                         (unsigned long)skipCount];
    }
}

- (void)rebuildChecksUI {
    for (NSView *view in [self.checksStack.arrangedSubviews copy]) {
        [self.checksStack removeArrangedSubview:view];
        [view removeFromSuperview];
    }

    for (NSUInteger idx = 0; idx < self.results.count; idx++) {
        PRCheckResult *r = self.results[idx];
        NSBox *card = [[NSBox alloc] init];
        card.boxType = NSBoxCustom;
        card.cornerRadius = 7.0;
        card.borderWidth = 1.0;
        card.borderColor = [NSColor separatorColor];
        card.fillColor = [NSColor controlBackgroundColor];
        card.translatesAutoresizingMaskIntoConstraints = NO;

        NSStackView *inner = [NSStackView stackViewWithViews:@[]];
        inner.orientation = NSUserInterfaceLayoutOrientationVertical;
        inner.alignment = NSLayoutAttributeLeading;
        inner.spacing = 6;
        inner.edgeInsets = NSEdgeInsetsMake(10, 12, 10, 12);
        inner.translatesAutoresizingMaskIntoConstraints = NO;
        [card addSubview:inner];
        [NSLayoutConstraint activateConstraints:@[
            [inner.topAnchor constraintEqualToAnchor:card.topAnchor],
            [inner.bottomAnchor constraintEqualToAnchor:card.bottomAnchor],
            [inner.leadingAnchor constraintEqualToAnchor:card.leadingAnchor],
            [inner.trailingAnchor constraintEqualToAnchor:card.trailingAnchor],
        ]];

        NSStackView *top = [NSStackView stackViewWithViews:@[]];
        top.orientation = NSUserInterfaceLayoutOrientationHorizontal;
        top.spacing = 10;

        NSTextField *title = [NSTextField labelWithString:[PRLocalizer text:r.titleKey language:self.language]];
        title.font = [NSFont boldSystemFontOfSize:13.0];

        NSTextField *badge = [NSTextField labelWithString:[PRLocalizer statusLabel:r.status language:self.language]];
        badge.font = [NSFont boldSystemFontOfSize:12.0];
        badge.textColor = [self colorForStatus:r.status];
        [badge setContentHuggingPriority:NSLayoutPriorityRequired forOrientation:NSLayoutConstraintOrientationHorizontal];

        NSButton *toggle = [NSButton buttonWithTitle:[PRLocalizer text:(r.expanded ? @"button.hide_details" : @"button.show_details")
                                                              language:self.language]
                                              target:self
                                              action:@selector(toggleDetails:)];
        toggle.tag = (NSInteger)idx;
        toggle.bezelStyle = NSBezelStyleInline;

        [top addArrangedSubview:title];
        [top addArrangedSubview:badge];
        [top addArrangedSubview:toggle];
        [inner addArrangedSubview:top];
        [top.widthAnchor constraintEqualToAnchor:inner.widthAnchor constant:-24].active = YES;

        NSTextField *summary = [NSTextField wrappingLabelWithString:
                                (r.summaryDetail ?: [PRLocalizer text:r.summaryKey language:self.language])];
        summary.font = [NSFont systemFontOfSize:12.0];
        summary.textColor = [NSColor secondaryLabelColor];
        [inner addArrangedSubview:summary];

        if (r.expanded) {
            NSString *timingLine = (r.durationMs > 0.0)
                ? [NSString stringWithFormat:@"duration_ms: %.1f\n\n", r.durationMs]
                : @"";
            NSString *diagText = [NSString stringWithFormat:@"%@%@", timingLine, (r.diagnostics.length > 0 ? r.diagnostics : @"—")];
            NSTextField *diag = [NSTextField wrappingLabelWithString:diagText];
            diag.font = [NSFont monospacedSystemFontOfSize:11.0 weight:NSFontWeightRegular];
            diag.selectable = YES;
            [inner addArrangedSubview:diag];
        }

        [self.checksStack addArrangedSubview:card];
        [card.widthAnchor constraintEqualToAnchor:self.checksStack.widthAnchor constant:-20].active = YES;
    }
}

- (void)languageChanged:(id)sender {
    (void)sender;
    NSInteger tag = self.languagePopup.selectedTag;
    self.language = (tag == (NSInteger)PRLanguageTh) ? PRLanguageTh : PRLanguageEnGB;
    [self applyLocalization];
}

- (void)quarantineToggled:(id)sender {
    (void)sender;
    self.runQuarantineProbe = (self.quarantineCheckbox.state == NSControlStateValueOn);
}

- (void)chooseTarget:(id)sender {
    (void)sender;
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseFiles = YES;
    panel.canChooseDirectories = NO;
    panel.allowsMultipleSelection = NO;
    panel.treatsFilePackagesAsDirectories = NO;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        if (result == NSModalResponseOK && panel.URL.path) {
            self.targetPath = panel.URL.path;
            [self applyLocalization];
        }
    }];
}

- (void)clearTarget:(id)sender {
    (void)sender;
    self.targetPath = nil;
    [self applyLocalization];
}

- (void)toggleDetails:(NSButton *)sender {
    NSInteger idx = sender.tag;
    if (idx >= 0 && idx < (NSInteger)self.results.count) {
        self.results[(NSUInteger)idx].expanded = !self.results[(NSUInteger)idx].expanded;
        [self rebuildChecksUI];
    }
}

- (void)runAllChecks:(id)sender {
    (void)sender;
    if (self.isRunning) return;
    self.isRunning = YES;

    NSDictionary *windowInfo = @{
        @"hasWindow": @(self.window != nil),
        @"scaleFactor": @(self.window ? self.window.backingScaleFactor : 1.0),
        @"screenDescription": self.window.screen.localizedName ?: @"Default Display",
    };

    NSArray<PRCheckResult *> *snapshot = [self.results copy];
    NSString *target = [self.targetPath copy];
    BOOL qProbe = self.runQuarantineProbe;
    PRLanguage lang = self.language;

    for (PRCheckResult *r in self.results) {
        r.status = PRCheckStatusRunning;
    }
    [self applyLocalization];

    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSDictionary<NSString *, id> *hostMeta = [PRRunner collectHostMetadata];
        for (NSUInteger idx = 0; idx < snapshot.count; idx++) {
            NSString *cid = snapshot[idx].checkID;
            PRCheckResult *updated = [PRRunner runCheckWithID:cid
                                                   targetPath:target
                                           runQuarantineProbe:qProbe
                                                     language:lang
                                                   windowInfo:windowInfo];
            dispatch_async(dispatch_get_main_queue(), ^{
                updated.expanded = self.results[idx].expanded;
                self.results[idx] = updated;
                [self rebuildChecksUI];
                [self updateSummaryLabel];
            });
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            self.cachedHostMetadata = hostMeta;
            self.hasCompletedRun = YES;
            self.isRunning = NO;
            [self applyLocalization];
        });
    });
}

- (void)copyReportJSON:(id)sender {
    (void)sender;
    if (!self.hasCompletedRun || self.isRunning) return;
    NSDictionary *report = [PRRunner buildReportDictionary:self.results
                                                  language:self.language
                                                targetPath:self.targetPath
                                              hostMetadata:(self.cachedHostMetadata ?: @{})];
    NSError *error = nil;
    NSData *jsonData = [NSJSONSerialization dataWithJSONObject:report
                                                       options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys
                                                         error:&error];
    if (!jsonData) {
        self.summaryLabel.stringValue = [NSString stringWithFormat:
                                         [PRLocalizer text:@"export.failed" language:self.language],
                                         error.localizedDescription ?: @"unknown"];
        return;
    }
    NSString *jsonString = [[NSString alloc] initWithData:jsonData encoding:NSUTF8StringEncoding];
    NSPasteboard *pb = [NSPasteboard generalPasteboard];
    [pb clearContents];
    [pb setString:(jsonString ?: @"{}") forType:NSPasteboardTypeString];
    self.summaryLabel.stringValue = [PRLocalizer text:@"copy.success" language:self.language];
}

- (void)exportReports:(id)sender {
    (void)sender;
    if (!self.hasCompletedRun || self.isRunning) return;
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseDirectories = YES;
    panel.canChooseFiles = NO;
    panel.canCreateDirectories = YES;
    panel.title = [PRLocalizer text:@"export.title" language:self.language];
    panel.message = [PRLocalizer text:@"export.message" language:self.language];
    NSString *desktop = [NSSearchPathForDirectoriesInDomains(NSDesktopDirectory, NSUserDomainMask, YES) firstObject];
    if (desktop) {
        panel.directoryURL = [NSURL fileURLWithPath:desktop];
    }

    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
        if (response != NSModalResponseOK || !panel.URL.path) return;
        NSMutableArray<NSString *> *written = [NSMutableArray array];
        NSError *error = nil;
        BOOL ok = [PRRunner writeReportFromResults:self.results
                                          language:self.language
                                        targetPath:self.targetPath
                                      hostMetadata:(self.cachedHostMetadata ?: @{})
                                       toDirectory:panel.URL.path
                                      writtenPaths:written
                                             error:&error];
        if (ok) {
            self.summaryLabel.stringValue = [NSString stringWithFormat:
                                             [PRLocalizer text:@"export.success" language:self.language],
                                             panel.URL.path];
        } else {
            self.summaryLabel.stringValue = [NSString stringWithFormat:
                                             [PRLocalizer text:@"export.failed" language:self.language],
                                             error.localizedDescription ?: @"unknown"];
        }
    }];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    (void)sender;
    return YES;
}

@end
