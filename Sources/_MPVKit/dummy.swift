// Libmpv embeds Swift objects. A Swift wrapper makes SwiftPM propagate the
// runtime and back-deployment libraries even to C/Objective-C-only clients.
import Swift

// MPVSpatial also uses the CoreMedia Swift overlay. Import it here so SwiftPM
// carries that overlay runtime into Objective-C-only app clients.
import CoreMedia
