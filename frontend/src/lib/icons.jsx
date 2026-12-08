import React from "react";
import {
  AlarmClock, ArrowDown, ArrowUp, BookOpen, Bell, Bike, CalendarClock, Clapperboard, Coffee, Coins, Crown, FileDown, Flame,
  Gift, GraduationCap, Handshake, Laptop, LayoutDashboard, Lock, Luggage, Moon, PartyPopper, PiggyBank, ReceiptText, Rocket,
  SendHorizontal, ShieldCheck, Smartphone, Sparkles, Sprout, Star, Sun, Target, ThumbsUp, Ticket, Trophy, Upload, User, Wallet, X, Zap,
} from "lucide-react";

// Stock icons (Lucide). Data files refer to icons by these names.
export const ICONS = {
  dashboard: LayoutDashboard, bell: Bell, upload: Upload, table: ReceiptText, wallet: Wallet, target: Target, ticket: Ticket,
  calendar: CalendarClock, user: User, sparkles: Sparkles, close: X, sun: Sun, moon: Moon, trophy: Trophy, lock: Lock,
  rocket: Rocket, sprout: Sprout, flame: Flame, crown: Crown, piggy: PiggyBank, shield: ShieldCheck, download: FileDown,
  cap: GraduationCap, alarm: AlarmClock, coins: Coins, handshake: Handshake, zap: Zap, star: Star, bike: Bike,
  phone: Smartphone, laptop: Laptop, luggage: Luggage, gift: Gift, coffee: Coffee, film: Clapperboard, book: BookOpen,
  up: ArrowUp, down: ArrowDown, party: PartyPopper, thumbs: ThumbsUp, send: SendHorizontal,
};

/** <Icon name="trophy" size={18} />. Unknown names (e.g. old saved emoji) fall back to a gift icon. */
export function Icon({ name, size = 18, className = "", ...rest }) {
  const C = ICONS[name] || Gift;
  return <C size={size} strokeWidth={1.9} className={`ico ${className}`} aria-hidden="true" {...rest} />;
}
