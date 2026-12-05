"""Derived, deterministic syllabus and retrieval metadata for original exam questions."""
import hashlib
import json
import re
import unicodedata

STATUSES = {"active", "out_of_current_syllabus", "legacy_elective", "deprecated_kind", "policy_outdated"}
BANDS = ("foundation", "intermediate", "advanced")
MATH_TOPICS = {
    "数列": r"数列|通项公式|前\s*.{0,10}项和|公差|公比",
    "函数与导数": r"函数|导数|零点|单调性|极值点|切线方程",
    "圆锥曲线": r"圆锥曲线|椭圆|抛物线|双曲线|离心率|准线",
    "立体几何": r"立体几何|棱[柱锥台]|球体|四面体|二面角|空间直角|正方体|平面.{0,12}垂直",
    "概率与统计": r"概率|随机|分布列|期望|方差|频率|抽样|回归|列联表|标准差",
    "三角函数与解三角形": r"三角函数|解三角形|三角形|余弦定理|正弦定理|\\(?:sin|cos|tan)\b",
    "平面向量": r"向量|数量积|overrightarrow",
    "集合与逻辑": r"集合|充分条件|必要条件|命题|子集",
    "复数": r"复数|虚部|共轭|复平面|虚数",
    "不等式与计数原理": r"不等式|排列|组合数|计数原理|二项式|展开式",
}
SCIENCE_TOPICS = {
    "physics": {
        "电磁感应": r"电磁感应|楞次|法拉第|磁通量|感应电动势|感应电流|切割磁感线|自感电动势",
        "动量与碰撞": r"动量|冲量|碰撞|反冲",
        "万有引力与天体": r"万有引力|天体|卫星|开普勒|近地点|远地点|引力常量",
        "静电场": r"静电|电势|电场强度|电场线|库仑|电容器|点电荷",
        "恒定与交变电路": r"电路|电阻|欧姆|变压器|交变电流|交流电|电源内阻",
        "磁场与洛伦兹力": r"洛伦兹|安培力|匀强磁场|磁感应强度|回旋加速器",
        "热学": r"热力学|理想气体|内能|热平衡|分子动理论|气缸|活塞",
        "光学与机械波": r"折射|光速|干涉|衍射|光波|简谐|机械波|波长|波速|全反射",
        "原子物理": r"原子核|能级|跃迁|光电效应|核反应|衰变|半衰期",
        "物理实验": r"实验装置|实验器材|实验步骤|测量.{0,8}(?:电阻|加速度)|测定|游标卡尺|螺旋测微器",
        "牛顿与功能": r"牛顿|合力|摩擦力|动能|机械能|做功|功率|功能关系",
        "力学与运动": r"加速度|位移|速度|平抛|直线运动|圆周运动|自由落体",
    },
    "chemistry": {
        "电化学": r"电化学|原电池|电解|电池|阳极|阴极|电极反应",
        "化学反应速率与平衡": r"反应速率|化学平衡|平衡常数|转化率|活化能|反应历程",
        "水溶液离子平衡": r"电离平衡|水解|溶度积|滴定|缓冲溶液|沉淀溶解|[pP]H",
        "工艺流程": r"工艺流程|工艺路线|浸出|焙烧|滤渣|浸取|母液",
        "有机化学": r"有机|同分异构|官能团|手性碳|合成路线|聚合反应|苯环",
        "实验综合": r"实验装置|实验操作|实验方案|实验现象|仪器|蒸馏|分液",
        "物质结构与周期律": r"周期表|周期律|电子排布|原子结构|价层电子|晶胞|杂化|共价键|电负性",
        "阿伏伽德罗与离子反应": r"阿伏[伽加]德罗|离子方程|离子反应|物质的量|粒子数|离子共存",
    },
    "biology": {
        "生态与环境": r"生态|种群|群落|食物网|食物链|环境容纳量|能量流动|生物多样性",
        "生命活动调节": r"激素|神经|免疫|内环境|稳态|反射弧|反馈调节",
        "细胞增殖与遗传": r"细胞分裂|有丝分裂|减数分裂|染色体|孟德尔|杂交|显性|隐性",
        "分子遗传与变异": r"遗传信息|基因突变|转录|翻译|DNA复制|碱基互补|遗传密码",
        "生物技术与工程": r"生物技术|组织培养|发酵工程|基因工程|细胞工程|胚胎工程",
        "细胞结构与代谢": r"细胞器|叶绿体|线粒体|光合作用|细胞呼吸|细胞膜|酶活性|ATP|代谢",
    },
}
HUMANITIES_TOPICS = {
    "politics": {
        "中国特色社会主义": r"中国特色社会主义|中国式现代化|社会主义初级阶段|改革开放|新民主主义|社会主义改造|共同富裕|脱贫攻坚|中华民族伟大复兴|中国梦|科学社会主义|空想社会主义|资本主义(?:基本矛盾|社会|危机)|原始社会|奴隶社会|封建社会|生产力与生产关系|经济基础与上层建筑|新时代|十个明确|十四个坚持|两个确立|两个维护|人类社会发展|马克思|恩格斯|共产主义|列宁",
        "经济与社会": r"市场经济|宏观调控|财政政策|货币政策|供给侧|高质量发展|新发展理念|实体经济|数字经济|民营经济|国有经济|公有制|非公有制|按劳分配|初次分配|再分配|第三次分配|社会保障|产业链|供应链|新质生产力|营商环境|企业经营|市场准入|公平竞争|专精特新|乡村振兴|绿色发展|碳达峰|碳中和|存款准备金率|利率|减税降费|国债|消费|投资|恩格尔系数|基尼系数|生产资料所有制|资源配置|经济体制|农民专业合作社|农村集体经济|收入分配|养老保险|医疗保险|劳动年龄人口|就业|工资|营销|农户|成本|利润|价格|供求|私营单位|企业|经济|产业|市场",
        "政治与法治": r"中国共产党|党的领导|全面从严治党|党建|党员|政党|人民民主|全过程人民民主|人民代表大会|人大代表|全国人大|政协|人民政协|民主党派|多党合作|民族区域自治|基层群众自治|村委会|居委会|社区治理|街道|社区|依法治国|法治政府|依法行政|严格执法|公正司法|全民守法|科学立法|宪法|政务公开|政府职能|监察委|人民法院|人民检察院|政治参与|人民当家作主|基层治理|自治机关|协商民主|立法机关|司法机关|人民政府|政府|公共服务|行政区划|协同机制|群众诉求|市民服务热线|国家治理|政务服务|民主决策|民主监督",
        "哲学与文化": r"哲学|唯物论|辩证法|认识论|历史唯物主义|唯物史观|物质|意识|主观能动性|客观规律|联系|发展|矛盾|对立统一|量变|质变|否定之否定|主要矛盾|矛盾的主要方面|实践|认识|真理|价值判断|价值选择|社会存在|社会意识|人民群众|传统文化|中华优秀传统文化|革命文化|社会主义先进文化|文化自信|文化创新|文化交流|文化多样性|民族精神|社会主义核心价值观|文化强国|文化遗产|非物质文化遗产|文明互鉴|文化传承|精神生活|雷锋精神|古典园林|审美|文化|精神|价值|规律|辩证",
        "当代国际政治与经济": r"国际关系|国家利益|主权国家|多极化|经济全球化|人类命运共同体|和平与发展|霸权主义|强权政治|联合国|安理会|世贸组织|WTO|金砖国家|上合组织|欧盟|东盟|亚太经合组织|一带一路|外交政策|独立自主|和平共处|单边主义|贸易保护|跨境电商|跨国公司|国家安全|政体|国体|议会制|总统制|联邦制|单一制|利益集团|政党制度|国际组织|全球治理|对外开放|外商投资|进口博览会|关税|发展中国家|国际合作|外交|世界各国|大国|国际社会|全球",
        "法律与生活": r"民法典|民事权利|人身权|姓名权|肖像权|名誉权|荣誉权|隐私权|财产权|物权|所有权|用益物权|担保物权|知识产权|著作权|专利权|商标权|合同|要约|承诺|违约责任|侵权责任|无过错侵权|过错推定|不可抗力|婚姻|继承|遗嘱|法定继承|夫妻共同财产|赡养|抚养|劳动合同|劳动争议|劳动仲裁|消费者权益|不正当竞争|依法纳税|诉讼|举证责任|人民调解|商事仲裁|上诉|起诉|原告|被告|法院判决|民事行为能力|债权|民事主体|法院|维权|侵权|违约|仲裁|调解",
        "逻辑与思维": r"形式逻辑|辩证思维|创新思维|同一律|矛盾律|排中律|概念的外延|概念的内涵|下定义|划分|直言判断|关系判断|联言判断|选言判断|假言判断|充分条件|必要条件|充要条件|演绎推理|三段论|归纳推理|类比推理|求同法|求异法|共变法|分析与综合|质量互变|辩证否定|聚合思维|发散思维|逆向思维|超前思维|联想思维|头脑风暴|逻辑错误|逻辑规则|逻辑推理|推理结构|换位推理|换质推理|科学思维|抽象思维|形象思维|逻辑|推理|思维|前提|结论",
    },
    "history": {
        "中国古代史": r"先秦|商朝|西周|春秋|战国|秦朝|秦汉|西汉|东汉|汉武帝|三国|魏晋|南北朝|隋唐|唐朝|唐太宗|安史之乱|五代十国|两宋|北宋|南宋|辽宋夏金|辽朝|金朝|西夏|元朝|明朝|明清|清朝|康乾|康熙|乾隆|雍正|嘉庆|甲骨文|青铜器|分封制|宗法制|郡县制|察举制|九品中正制|科举制|三省六部|行省制|内阁|军机处|儒家|法家|道家|理学|心学|丝绸之路|郑和|一条鞭法|摊丁入亩|均田制|租庸调制|两税法|王安石变法|商鞅变法|北魏孝文帝|大运河|藩镇|土司|改土归流|十三行|闭关锁国|汉代|唐代|宋代|元代|明代|清代|汉朝|隋朝|宋朝|周代|秦代|古代中国|孔尚任",
        "中国近代史": r"鸦片战争|南京条约|太平天国|洋务运动|甲午|马关条约|戊戌变法|维新变法|百日维新|义和团|辛丑条约|辛亥革命|中华民国|临时约法|北洋政府|北洋军阀|新文化运动|五四运动|中共一大|国民革命|北伐|国民政府|井冈山|长征|遵义会议|抗日战争|抗战|全民族抗战|七七事变|九一八|延安|边区|解放战争|渡江战役|三大战役|晚清|清末新政|民国|民族资本主义|半殖民地|实业救国|救亡图存|通商口岸|租界|海关税务司|严复|近代中国|18[4-9]\d年|19[0-3]\d年|194[0-8]年",
        "中国现代史": r"新中国|中华人民共和国|开国大典|土地改革|抗美援朝|一五计划|第一个五年计划|三大改造|社会主义改造|中共八大|人民代表大会制度|和平共处五项原则|万隆会议|两弹一星|恢复联合国|中美建交|十一届三中全会|改革开放|家庭联产承包|经济特区|国企改革|社会主义市场经济|浦东开发|加入世贸|邓小平|南方谈话|一国两制|香港回归|澳门回归|建国初期|新时期|1949年|19[5-9]\d年|20[0-2]\d年",
        "世界古代史": r"古埃及|两河流域|古巴比伦|汉谟拉比|古印度|种姓制度|古希腊|雅典|斯巴达|伯里克利|亚历山大|罗马共和国|罗马帝国|古罗马|十二铜表法|罗马法|拜占庭|查士丁尼|中世纪|西欧封建|封君封臣|庄园|农奴|教皇|阿拉伯帝国|奥斯曼|笈多|德里苏丹|大化改新|幕府|玛雅|阿兹特克|印加|阿克苏姆|桑海|廷巴克图|大津巴布韦|公民大会|城邦|波斯帝国|公元前",
        "世界近现代史": r"新航路开辟|哥伦布|麦哲伦|殖民扩张|三角贸易|价格革命|商业革命|文艺复兴|宗教改革|启蒙运动|科学革命|牛顿|英国资产阶级革命|光荣革命|权利法案|美国独立战争|1787年宪法|法国大革命|拿破仑|工业革命|蒸汽机|马克思主义|共产党宣言|巴黎公社|明治维新|农奴制改革|德意志统一|第二次工业革命|垄断组织|第一次世界大战|一战|凡尔赛|华盛顿体系|十月革命|苏联|苏俄|新经济政策|斯大林|经济大危机|罗斯福新政|第二次世界大战|二战|法西斯|冷战|马歇尔计划|北约|华约|杜鲁门主义|美苏争霸|不结盟运动|欧共体|欧盟|非殖民化|亚非拉民族独立|世界银行|布雷顿森林|殖民地|英国|法国|美国|德国|俄国|日本|欧洲|拉丁美洲|非洲|世界市场",
        "制度与治理": r"官僚|政治体制|中央集权|地方行政|选官|监察|考核|户籍|法典|律令|礼法|宪法|议会|三权分立|文官制度|外交|条约|国际法|民族政策|边疆治理|基层治理|保甲|里甲|乡约|赋役|税制|财政|关税|社会保障|福利国家|治理|政权|行政|制度|改革|变法|官员|政府",
        "经济与社会生活": r"农业|耕作|水利|粮食|物种交流|玉米|番薯|马铃薯|手工业|冶铁|纺织|瓷器|商业|贸易|市镇|商帮|集市|货币|白银|纸币|交子|银行|股份公司|金融|工厂制度|城市化|铁路|轮船|运河|医疗|卫生|防疫|人口|移民|社会生活|服饰|饮食|雇佣劳动|劳工|民生|经济|商品|市场|工业|生产",
        "文化交流与传承": r"文化|思想|学术|教育|书院|学校|大学|印刷术|造纸术|书籍|报刊|文献|博物馆|图书馆|文化遗产|佛教|道教|儒学|基督教|伊斯兰教|西学东渐|中学西传|传教士|翻译|文学|艺术|绘画|雕塑|建筑|科技|天文|历法|医学|本草|农书|戏曲|诗文|剧本",
        "历史论述与史料实证": r"史料|考古|出土|文物|铭文|碑刻|简牍|墓葬|遗址|壁画|日记|书信|档案|口述|实证|互证|史学|历史解释|论题|论述|阐释|评述|撰写|短文|提炼观点|自拟论题|史论结合|说明理由|提取.{0,12}信息|写一则|观点",
    },
    "geography": {
        "地球运动与大气": r"地球运动|自转|公转|昼夜长短|正午太阳高度|太阳方位|太阳视运动|日出|日落|地方时|区时|时区|恒星[日年]|回归年|星空|天顶|经度|纬度|节气|立春|惊蛰|芒种|白露|春分|秋分|夏至|冬至|太阳辐射|大气受热|逆温|热力环流|山谷风|海陆风|城市热岛|风向|风速|风力|气压带|风带|季风|锋面|冷锋|暖锋|准静止锋|气旋|反气旋|台风|飓风|降水|降雪|霜冻|大雾|气候|气温|温差|积温|热量|蒸发|干湿|焚风|天气系统|等压线|等温线|盛行风|信风|西风|大气环流|雨季|旱季|太阳高度|光照|风沙",
        "水体与地貌": r"河流|流域|水系|径流|流量|水位|汛期|枯水期|含沙量|凌汛|冰川|积雪|冻土|地下水|泉水|湖泊|湿地|沼泽|水循环|下渗|洋流|暖流|寒流|海水温度|海水盐度|潮汐|海浪|海气|厄尔尼诺|拉尼娜|地壳|板块|断层|褶皱|背斜|向斜|岩浆|变质岩|沉积岩|花岗岩|玄武岩|石灰岩|喀斯特|丹霞|雅丹|风蚀|风积|沙丘|黄土|流水侵蚀|流水堆积|冲积扇|三角洲|河漫滩|河流阶地|峡谷|牛轭湖|冰川地貌|海岸地貌|海岸线|海平面|滑坡|泥石流|地层|海拔|坡度|地形|地貌|河谷|河床|泥沙|侵蚀|沉积|堆积|入海口|水文|冰盖|岩层|河道|湖面|水面|水库",
        "自然地理整体性与差异性": r"整体性|差异性|自然带|植被|森林|草原|荒漠|苔原|雨林|常绿阔叶林|落叶阔叶林|针叶林|灌丛|草甸|林线|雪线|垂直带谱|垂直分异|纬度地带性|干湿度地带性|地方性分异|土壤|黑土|红壤|盐碱化|有机质|腐殖质|成土|枯枝落叶|生物多样性|候鸟|物候|生态系统|碳循环|演替|冻土退化|林木|树种|群落|牧草|植物|生态",
        "人口与城乡空间": r"人口迁移|人口流动|人口老龄化|出生率|死亡率|自然增长率|人口容量|环境承载力|城镇化|城市化|郊区城市化|逆城市化|城乡融合|功能区|商业区|住宅区|工业区|CBD|地租|土地利用|空间结构|城市群|都市圈|中心地|聚落|乡村|古村落|传统民居|地域文化|通勤|职住|人口|城镇|城市空间|市区|郊区|居民|村庄|街区|城市",
        "产业区位与交通": r"农业|耕地|种植|畜牧|渔业|牧场|梯田|温室大棚|农产品|商品率|灌溉|熟制|工业|制造业|工厂|产业集聚|产业分散|产业转移|产业升级|产业链|供应链|高新技术|服务业|电商|物流|旅游业|区位|原料|市场|劳动力|运费|交通|铁路|高铁|公路|港口|航运|水运|航空|管道|桥梁|隧道|枢纽|企业|产业|作坊|种质|养殖|园区|生产|经济|作物|能源",
        "区域发展与生态安全": r"区域发展|区域协调|资源枯竭|资源型城市|资源调配|西气东输|西电东送|南水北调|流域综合开发|生态脆弱|荒漠化|石漠化|水土流失|湿地退化|盐渍化|生态修复|生态安全|国家公园|自然保护区|耕地安全|粮食安全|能源安全|海洋权益|海洋空间|碳达峰|碳中和|可持续发展|循环经济|绿色发展|防灾减灾|遥感|GIS|GNSS|北斗|生态环境|生态保护|生态效益|清洁能源|风电|光伏|退耕|治沙|旱情监测",
        "地理图表与剖面分析": r"等高线|等压线|等温线|等降水量线|等潜水位线|等值线|剖面图|地形剖面|地质剖面|土壤剖面|统计图|折线图|柱状图|扇形图|玫瑰图|三角坐标|分布图|景观图|遥感影像|经纬网|比例尺|绘制|补绘|画图|结构框图|示意图|图示|图中",
    },
}
REMOVED = {
    "三视图": r"三视图|[正侧俯主左右]视图|[正侧]（[主左右]）视图",
    "程序框图": r"程序框图|算法框图|程序流程图",
    "线性规划": r"线性规划|可行域|约束条件.{0,180}(?:目标函数|最大值|最小值)|目标函数.{0,120}约束条件",
    "极坐标与参数方程（选修4-4）": r"极坐标|极径|极轴|参数方程|选修\s*4\s*[-－—]\s*4",
    "不等式选讲（选修4-5）": r"不等式选讲|选修\s*4\s*[-－—]\s*5|绝对值不等式.{0,12}选[做考]",
    "定积分": r"定积分|微积分|\\int\s*(?:\\limits\s*)?_",
    "几何证明选讲": r"几何证明选讲|选修\s*4\s*[-－—]\s*1",
}
LEGACY_OPTION = r"(?<!选择性)选修\s*(?:模块\s*)?[1-6一二三四五六]|旧文综选考|选考模块"
HUMANITIES_ELECTIVES = {
    "history": re.compile(LEGACY_OPTION +
        r"|历史上重大改革回眸|20世纪的?战争与和平|中外历史人物评说"
        r"|近代社会的民主思想与实践|探索历史的奥秘|世界文化遗产荟萃"),
    "geography": re.compile(LEGACY_OPTION +
        r"|旅游地理|自然灾害与防治|城乡规划|海洋地理|宇宙与地球"
        r"|[【\[(]\s*地理\s*[-—–:]+\s*(?:选修\s*6\s*[:.\s]*)?环境保护"
        r"|(?:^|\n)\s*选做题.{0,30}环境保护"),
}
POLITICS_OUTDATED = re.compile(
    r"《(?:经济生活|政治生活|文化生活|生活与哲学|国家和国际组织常识|科学社会主义常识|"
    r"经济学常识|公民道德与伦理常识|生活中的法律常识|科学思维常识)》"
    r"|(?:婚姻法|继承法|合同法|物权法|侵权责任法|担保法|民法通则)"
    r"(?!.{0,12}(?:废止|编纂|纳入|整合|前身|演变|历史))"
    r"|全面建成小康社会.{0,16}(?:目标|冲刺|决胜|2020年实现)"
    r"|国家工商行政管理总局|国家质量监督检验检疫总局|国家食品药品监督管理总局|"
    r"环境保护部(?!门)|国土资源部|国家卫生和计划生育委员会|银监会|保监会|中国银行保险监督管理委员会"
    r"|计划生育.{0,8}独生子女政策"
)


def normalized(text):
    text = unicodedata.normalize("NFKC", str(text))
    text = re.sub(r"^\s*(?:第\s*\d+\s*题[.、:：]?|\d{1,3}[、．]|\d{1,3}\.(?!\d))\s*", "", text)
    text = re.sub(r"\\(?:qquad|quad|left|right)\b|\\[,;! ]|\\[()[\]]|\$", "", text)
    text = text.replace(r"\dfrac", r"\frac").replace("−", "-")
    text = re.sub(r"([_^])\{([A-Za-z0-9])\}", r"\1\2", text)
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"(?<=[\u3400-\u9fff])[,.:!;]|[,.:;](?=[\u3400-\u9fff])", "", text)
    # Preserve decimals, factorials, interval endpoints and coordinate pairs.
    return re.sub(r"[。？?、]|[.]$|[,;:]$|\(\)$", "", text)


def content_fingerprint(q):
    raw = q["stem"]
    markers = iter(range(1, raw.count("（子项）") + 1))
    raw = re.sub("（子项）", lambda _: f"（{next(markers)}）", raw)
    if q.get("asset_refs"):
        raw = re.sub(r"\[图[：:][^\]\n]+\]", "", raw)
    stem = normalized(raw)
    options = [normalized(value) for _, value in sorted((q.get("options") or {}).items())]
    parts = [normalized(p["text"] if isinstance(p, dict) else p) for p in q.get("parts") or ()]
    parts = [part for part in parts if part not in stem]
    assets = [a.get("plaintext_sha256") or a.get("sha256") for a in q.get("asset_refs", ())]
    material = q.get("passage_meta") or q.get("passage_text") or q.get("listening_text") or ""
    value = [stem, options, parts, assets, material]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def topic_name(subject, name):
    name = unicodedata.normalize("NFKC", name).strip()
    if subject == "math":
        return {"概率统计": "概率与统计", "函数导数": "函数与导数", "三角与解三角形": "三角函数与解三角形",
                "等差数列": "数列", "等比数列": "数列"}.get(name, name)
    return name


def _humanities_scores(subject, stem, options, passage, topic):
    question = unicodedata.normalize("NFKC", " ".join((stem, *options)))
    scores = {name: 2 * len(re.findall(pattern, question)) +
                    len(re.findall(pattern, passage)) + 3 * len(re.findall(pattern, topic))
              for name, pattern in HUMANITIES_TOPICS[subject].items()}
    if subject == "history" and re.search(r"自拟论题|提炼.{0,8}观点|写一则|短文|加以阐述|进行阐释|历史论述", question):
        scores["历史论述与史料实证"] += 6
    if subject == "geography" and re.search(
            r"绘制|补绘|画图|结构框图|剖面图|等(?:高|气温|温|压|降水|潜水位)线", question):
        scores["地理图表与剖面分析"] += 3
    return scores


def _humanities_status(subject, q, heading, primary, status, reason):
    year = q.get("year")
    if subject in HUMANITIES_ELECTIVES:
        if marker := HUMANITIES_ELECTIVES[subject].search(heading):
            return "legacy_elective", "原卷旧选考模块：" + marker.group()
        if year is not None and year <= 2023 and any(
                q["number"] in group["numbers"] for group in q.get("optional_groups", ())):
            return "legacy_elective", "原卷旧文综选考分组"
    if subject == "politics":
        if marker := POLITICS_OUTDATED.search(heading):
            return "policy_outdated", "原卷旧政策或教材：" + marker.group()
        if year is not None and year < 2021 and (
                primary not in ("哲学与文化", "逻辑与思维")
                or re.search(r"经济|政治|政府|党|国际|消费|财政|外交|法治|市场", heading)):
            return "policy_outdated", "早于现行思想政治归档基准"
    return status, reason


def metadata(subject, q, count=None):
    parts = [p.get("text", "") if isinstance(p, dict) else p for p in q.get("parts") or ()]
    stem = " ".join([q["stem"], *parts])
    topic = topic_name(subject, q.get("topic") or "")
    supplied = q.get("knowledge_tags") or []
    if not isinstance(supplied, list) or not all(isinstance(tag, str) and tag.strip() for tag in supplied):
        raise ValueError("知识点标签须为非空字符串列表")
    tags = list(dict.fromkeys(topic_name(subject, tag) for tag in supplied))
    primary = topic_name(subject, q.get("primary_topic") or "")
    status = q.get("syllabus_status", "active")
    reason = q.get("syllabus_reason", "")
    if subject == "math":
        score = {k: len(re.findall(pattern, stem)) for k, pattern in MATH_TOPICS.items()}
        # Named sequence data and an explicit request for a general term outweigh incidental vocabulary.
        if re.search(r"(?:等差|等比)数列|通项公式|数列.{0,22}前.{0,10}项和", stem):
            score["数列"] += 3
        if score["圆锥曲线"] and re.search(r"求.{0,35}(?:离心率|[椭圆双曲线抛物线]的方程)|焦点.{0,12}轨迹", stem, re.S):
            score["圆锥曲线"] += 6
        if re.search(r"成(?:等差|等比)数列", stem) and not re.search(r"通项|项和|数列.{0,24}第.{0,7}项", stem):
            score["数列"] = min(score["数列"], 1)
        options = (q.get("options") or {}).values()
        if len(options) >= 3 and all(re.search("充分|必要|充要", value) for value in options):
            score["集合与逻辑"] = max(score.values()) + 1
        for k in sorted(score, key=score.get, reverse=True):
            if score[k] and k not in tags:
                tags.append(k)
        for label, pattern in REMOVED.items():
            if re.search(pattern, topic + " " + stem, re.S):
                status, reason = "out_of_current_syllabus", label
                break
        if (q["kind"] == "optional_response" or status == "legacy_elective") and status != "out_of_current_syllabus" and (
                "不等式" in stem or "|" in stem or "绝对值" in stem):
            status, reason = "out_of_current_syllabus", "不等式选讲（旧卷选考）"
        if status == "legacy_elective" and re.search("圆.{0,60}切线|弦切角|圆内接四边形|相交弦", stem):
            status, reason = "out_of_current_syllabus", "几何证明选讲"

    elif subject == "english" and re.search("短文改错|short_passage_correction", topic + stem + q["kind"]):
        status, reason = "deprecated_kind", "旧英语短文改错"
    elif subject in SCIENCE_TOPICS:
        scores = {name: len(re.findall(pattern, stem)) + 3 * len(re.findall(pattern, topic))
                  for name, pattern in SCIENCE_TOPICS[subject].items()}
        for name in sorted(scores, key=scores.get, reverse=True):
            if scores[name] and name not in tags:
                tags.append(name)
        heading = unicodedata.normalize("NFKC", " ".join((q.get("source_section") or "", topic, stem)))
        marker = re.search(r"(?<!选择性)选修\s*(?:模块\s*)?[1-6一二三四五六](?:\s*[-－—]\s*\d)?|旧理综选考|选考模块", heading)
        if marker:
            status, reason = "legacy_elective", "原卷旧选考模块：" + marker.group()
    elif subject in HUMANITIES_TOPICS:
        passage = unicodedata.normalize("NFKC", q.get("passage_text") or "")
        scores = _humanities_scores(subject, stem, (q.get("options") or {}).values(), passage, topic)
        for name in sorted(scores, key=scores.get, reverse=True):
            if scores[name] and name not in tags:
                tags.append(name)
        heading = unicodedata.normalize("NFKC", "\n".join((q.get("source_section") or "", topic, passage, stem)))
        status, reason = _humanities_status(subject, q, heading, primary or next(iter(tags), "综合"), status, reason)
    if topic and topic not in tags:
        tags.append(topic)
    primary = primary or next(iter(tags), "综合")
    band = q.get("difficulty_band")
    if not band:
        ratio = q["number"] / max(count or 22, 1)
        band = BANDS[2 if ratio >= .83 else 1 if ratio >= .4 else 0]
    if status not in STATUSES or band not in BANDS:
        raise ValueError("未知课标状态或难度")
    return {"primary_topic": primary, "knowledge_tags": list(dict.fromkeys([primary, *tags])),
            "syllabus_status": status, "syllabus_reason": reason, "difficulty_band": band,
            "content_fingerprint": content_fingerprint(q)}
