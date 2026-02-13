#!/usr/bin/env python3
"""
Random Password Generator
Generates secure, customizable passwords.
"""

import secrets
import string
import argparse


def generate_password(
    length: int = 16,
    uppercase: bool = True,
    lowercase: bool = True,
    digits: bool = True,
    symbols: bool = True,
    exclude_ambiguous: bool = False,
    custom_symbols: str | None = None,
) -> str:
    """
    Generate a cryptographically secure random password.
    
    Args:
        length: Password length (default 16)
        uppercase: Include A-Z
        lowercase: Include a-z
        digits: Include 0-9
        symbols: Include special characters
        exclude_ambiguous: Remove similar chars (0O, 1lI)
        custom_symbols: Override default symbol set
    
    Returns:
        Generated password string
    """
    chars = ""
    required = []
    
    if uppercase:
        upper = string.ascii_uppercase
        if exclude_ambiguous:
            upper = upper.replace("O", "").replace("I", "")
        chars += upper
        required.append(secrets.choice(upper))
    
    if lowercase:
        lower = string.ascii_lowercase
        if exclude_ambiguous:
            lower = lower.replace("l", "")
        chars += lower
        required.append(secrets.choice(lower))
    
    if digits:
        nums = string.digits
        if exclude_ambiguous:
            nums = nums.replace("0", "").replace("1", "")
        chars += nums
        required.append(secrets.choice(nums))
    
    if symbols:
        syms = custom_symbols or "!@#$%^&*()_+-=[]{}|;:,.<>?"
        chars += syms
        required.append(secrets.choice(syms))
    
    if not chars:
        raise ValueError("At least one character set must be enabled")
    
    if length < len(required):
        raise ValueError(f"Length must be at least {len(required)} for selected options")
    
    # Fill remaining length
    remaining = length - len(required)
    password_chars = required + [secrets.choice(chars) for _ in range(remaining)]
    
    # Shuffle to randomize position of required chars
    secrets.SystemRandom().shuffle(password_chars)
    
    return "".join(password_chars)


def generate_passphrase(words: int = 4, separator: str = "-") -> str:
    """
    Generate a passphrase using random words.
    Uses EFF's short wordlist approach with common words.
    """
    wordlist = [
        "apple", "brave", "cloud", "dance", "eagle", "flame", "grape", "heart",
        "ivory", "jewel", "kite", "lemon", "maple", "night", "ocean", "piano",
        "queen", "river", "storm", "tiger", "umbra", "vivid", "whale", "xenon",
        "yacht", "zebra", "amber", "blaze", "coral", "delta", "ember", "frost",
        "ghost", "haven", "inlet", "joker", "karma", "lotus", "mango", "noble",
        "oasis", "pearl", "quest", "radar", "solar", "tempo", "ultra", "vapor",
        "woven", "xerox", "yield", "zonal", "alpha", "brisk", "crisp", "drift",
        "epoch", "flora", "glide", "haste", "index", "jazzy", "knack", "lunar",
    ]
    return separator.join(secrets.choice(wordlist) for _ in range(words))


def check_strength(password: str) -> dict:
    """Analyze password strength."""
    checks = {
        "length": len(password) >= 12,
        "uppercase": any(c.isupper() for c in password),
        "lowercase": any(c.islower() for c in password),
        "digits": any(c.isdigit() for c in password),
        "symbols": any(c in string.punctuation for c in password),
    }
    
    score = sum(checks.values())
    if len(password) >= 16:
        score += 1
    if len(password) >= 20:
        score += 1
    
    levels = {0: "Very Weak", 1: "Weak", 2: "Weak", 3: "Fair", 
              4: "Good", 5: "Strong", 6: "Very Strong", 7: "Excellent"}
    
    return {
        "score": score,
        "max_score": 7,
        "level": levels.get(score, "Excellent"),
        "checks": checks,
        "length": len(password),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Generate secure random passwords",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                     # Default 16-char password
  %(prog)s -l 24               # 24-character password
  %(prog)s -l 12 --no-symbols  # 12 chars, no symbols
  %(prog)s -n 5                # Generate 5 passwords
  %(prog)s --passphrase        # Generate word-based passphrase
  %(prog)s --check "mypass"    # Check password strength
        """
    )
    
    parser.add_argument("-l", "--length", type=int, default=16,
                        help="Password length (default: 16)")
    parser.add_argument("-n", "--count", type=int, default=1,
                        help="Number of passwords to generate")
    parser.add_argument("--no-upper", action="store_true",
                        help="Exclude uppercase letters")
    parser.add_argument("--no-lower", action="store_true",
                        help="Exclude lowercase letters")
    parser.add_argument("--no-digits", action="store_true",
                        help="Exclude digits")
    parser.add_argument("--no-symbols", action="store_true",
                        help="Exclude symbols")
    parser.add_argument("--exclude-ambiguous", action="store_true",
                        help="Exclude ambiguous characters (0O1lI)")
    parser.add_argument("--symbols", type=str,
                        help="Custom symbol set")
    parser.add_argument("--passphrase", action="store_true",
                        help="Generate word-based passphrase")
    parser.add_argument("--words", type=int, default=4,
                        help="Number of words in passphrase (default: 4)")
    parser.add_argument("--separator", type=str, default="-",
                        help="Word separator for passphrase (default: -)")
    parser.add_argument("--check", type=str, metavar="PASSWORD",
                        help="Check strength of a password")
    
    args = parser.parse_args()
    
    # Check mode
    if args.check:
        result = check_strength(args.check)
        print(f"Password: {'*' * len(args.check)}")
        print(f"Length: {result['length']}")
        print(f"Strength: {result['level']} ({result['score']}/{result['max_score']})")
        print("Checks:")
        for check, passed in result['checks'].items():
            status = "✓" if passed else "✗"
            print(f"  {status} {check}")
        return
    
    # Generate mode
    for i in range(args.count):
        if args.passphrase:
            password = generate_passphrase(args.words, args.separator)
        else:
            password = generate_password(
                length=args.length,
                uppercase=not args.no_upper,
                lowercase=not args.no_lower,
                digits=not args.no_digits,
                symbols=not args.no_symbols,
                exclude_ambiguous=args.exclude_ambiguous,
                custom_symbols=args.symbols,
            )
        print(password)


if __name__ == "__main__":
    main()
