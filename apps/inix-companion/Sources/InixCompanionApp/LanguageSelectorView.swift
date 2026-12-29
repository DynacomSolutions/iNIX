import SwiftUI
import InixCompanionCore

/// Compact, accessible country-flag dropdown language selector (`en-GB` / `th`).
/// Uses crisp vector country flags inside a native SwiftUI `Menu` dropdown.
struct LanguageDropdownMenu: View {
    @Binding var language: AppLanguage

    var body: some View {
        Menu {
            ForEach(AppLanguage.allCases) { option in
                Button {
                    language = option
                } label: {
                    HStack(spacing: 8) {
                        CountryFlagBadge(language: option)
                        Text(option.nativeDisplayName)
                        if option == language {
                            Image(systemName: "checkmark")
                        }
                    }
                }
            }
        } label: {
            HStack(spacing: 6) {
                CountryFlagBadge(language: language)
                Text(language.nativeDisplayName)
                    .font(.subheadline.weight(.medium))
                    .lineLimit(1)
                Image(systemName: "chevron.down")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(Color.secondary.opacity(0.12), in: Capsule())
        }
        .accessibilityLabel(CompanionLocalizer.text("language.picker.accessibility", language: language))
        .accessibilityValue(language.nativeDisplayName)
    }
}

/// Vector country flag badge so rendering stays crisp across iOS versions without
/// relying solely on emoji font fallback.
struct CountryFlagBadge: View {
    let language: AppLanguage
    var width: CGFloat = 22
    var height: CGFloat = 15

    var body: some View {
        Canvas { context, size in
            let rect = CGRect(origin: .zero, size: size)
            switch language {
            case .enGB:
                // Union Jack simplified vector rendering (navy base, white & red saltire/cross).
                context.fill(Path(rect), with: .color(Color(red: 0.004, green: 0.129, blue: 0.412)))

                var whiteDiag = Path()
                whiteDiag.move(to: .zero)
                whiteDiag.addLine(to: CGPoint(x: size.width, y: size.height))
                whiteDiag.move(to: CGPoint(x: size.width, y: 0))
                whiteDiag.addLine(to: CGPoint(x: 0, y: size.height))
                context.stroke(whiteDiag, with: .color(.white), lineWidth: size.height * 0.28)

                var redDiag = Path()
                redDiag.move(to: .zero)
                redDiag.addLine(to: CGPoint(x: size.width, y: size.height))
                redDiag.move(to: CGPoint(x: size.width, y: 0))
                redDiag.addLine(to: CGPoint(x: 0, y: size.height))
                context.stroke(redDiag, with: .color(Color(red: 0.784, green: 0.063, blue: 0.180)), lineWidth: size.height * 0.12)

                let vWhite = CGRect(x: size.width * 0.36, y: 0, width: size.width * 0.28, height: size.height)
                let hWhite = CGRect(x: 0, y: size.height * 0.30, width: size.width, height: size.height * 0.40)
                context.fill(Path(vWhite), with: .color(.white))
                context.fill(Path(hWhite), with: .color(.white))

                let vRed = CGRect(x: size.width * 0.41, y: 0, width: size.width * 0.18, height: size.height)
                let hRed = CGRect(x: 0, y: size.height * 0.38, width: size.width, height: size.height * 0.24)
                context.fill(Path(vRed), with: .color(Color(red: 0.784, green: 0.063, blue: 0.180)))
                context.fill(Path(hRed), with: .color(Color(red: 0.784, green: 0.063, blue: 0.180)))

            case .th:
                // Thai Tricolour: red / white / blue (double) / white / red (1:1:2:1:1).
                let unit = size.height / 6.0
                let red = Color(red: 0.647, green: 0.098, blue: 0.192)
                let navy = Color(red: 0.176, green: 0.165, blue: 0.290)
                context.fill(Path(CGRect(x: 0, y: 0, width: size.width, height: unit)), with: .color(red))
                context.fill(Path(CGRect(x: 0, y: unit, width: size.width, height: unit)), with: .color(.white))
                context.fill(Path(CGRect(x: 0, y: unit * 2, width: size.width, height: unit * 2)), with: .color(navy))
                context.fill(Path(CGRect(x: 0, y: unit * 4, width: size.width, height: unit)), with: .color(.white))
                context.fill(Path(CGRect(x: 0, y: unit * 5, width: size.width, height: unit)), with: .color(red))
            }
        }
        .frame(width: width, height: height)
        .clipShape(RoundedRectangle(cornerRadius: 3, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 3, style: .continuous)
                .stroke(Color.primary.opacity(0.18), lineWidth: 0.5)
        )
        .accessibilityHidden(true)
    }
}

/// Explicit text status pill (never an unlabelled red dot).
struct StatusTextBadge: View {
    let text: String
    let tint: Color

    var body: some View {
        Text(text)
            .font(.caption.weight(.semibold))
            .foregroundStyle(tint)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(tint.opacity(0.14), in: Capsule())
            .lineLimit(1)
            .fixedSize(horizontal: true, vertical: false)
    }
}
