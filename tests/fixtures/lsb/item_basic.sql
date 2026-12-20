-- Excerpt of LandSandBoat's sql/item_basic.sql
INSERT INTO `item_basic` VALUES (643,0,'chunk_of_iron_ore','iron_ore','鉄鉱',@GENERAL_TYPE,12,@FLAG_MYSTERY_BOX,@SMITHING,150);
INSERT INTO `item_basic` VALUES (737,0,'chunk_of_gold_ore','gold_ore','金鉱',@GENERAL_TYPE,12,@FLAG_MYSTERY_BOX,@GOLDSMITHING,420);
INSERT INTO `item_basic` VALUES (769,0,'red_rock','red_rock','赤石',@GENERAL_TYPE,12,@FLAG_MYSTERY_BOX,@GOLDSMITHING,200);
INSERT INTO `item_basic` VALUES (928,0,'pinch_of_bomb_ash','bomb_ash','ボムの灰',@GENERAL_TYPE,12,@FLAG_MYSTERY_BOX,@ALCHEMY,103);
INSERT INTO `item_basic` VALUES (4401,0,'moat_carp','moat_carp','堀ブナ',@USABLE_TYPE,12,@FLAG_MYSTERY_BOX | @FLAG_MOG_GARDEN | @FLAG_CANUSE | @FLAG_CANTRADENPC,@FISH,10);
INSERT INTO `item_basic` VALUES (5789,0,'moat_carp','moat_carp','堀ブナ',@USABLE_TYPE,1,@FLAG_MOG_GARDEN | @FLAG_NOAUCTION | @FLAG_CANUSE | @FLAG_CANTRADENPC | @FLAG_NOSALE | @FLAG_NODELIVERY,@NONE,0);
INSERT INTO `item_basic` VALUES (13454,0,'copper_ring','copper_ring','カッパーリング',@EQUIPMENT_TYPE,1,@FLAG_MYSTERY_BOX | @FLAG_INSCRIBABLE | @FLAG_CANEQUIP,@RINGS,19);
INSERT INTO `item_basic` VALUES (16535,0,'bronze_sword','bronze_sword','ブロンズソード',@WEAPON_TYPE,1,@FLAG_MYSTERY_BOX | @FLAG_INSCRIBABLE | @FLAG_CANEQUIP,@SWORD,67);
INSERT INTO `item_basic` VALUES (17316,0,'bomb_arm','bomb_arm','ボムのうで',@WEAPON_TYPE,12,@FLAG_MYSTERY_BOX | @FLAG_CANEQUIP,@AMMUNITION,150);
